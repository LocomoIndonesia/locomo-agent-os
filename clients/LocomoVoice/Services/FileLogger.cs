using System;
using System.Collections.Concurrent;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Extensions.Logging;

namespace LocomoVoice.Services
{
    public class FileLoggerProvider : ILoggerProvider
    {
        private readonly string _logDirectory;
        private readonly ConcurrentQueue<string> _messageQueue = new();
        private readonly CancellationTokenSource _cts = new();
        private readonly Task _writeTask;

        public FileLoggerProvider(string? customLogDir = null)
        {
            if (!string.IsNullOrEmpty(customLogDir))
            {
                _logDirectory = customLogDir;
            }
            else
            {
                var appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
                _logDirectory = Path.Combine(appData, "LocomoVoice", "logs");
            }

            try
            {
                Directory.CreateDirectory(_logDirectory);
                // Buat juga folder lokal di bin/logs jika bisa
                var localLogDir = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "logs");
                Directory.CreateDirectory(localLogDir);
            }
            catch { }

            _writeTask = Task.Run(ProcessQueueAsync);
        }

        public ILogger CreateLogger(string categoryName)
        {
            return new FileLogger(categoryName, this);
        }

        internal void EnqueueMessage(string message)
        {
            _messageQueue.Enqueue(message);
        }

        private async Task ProcessQueueAsync()
        {
            while (!_cts.IsCancellationRequested)
            {
                if (_messageQueue.TryDequeue(out var message))
                {
                    try
                    {
                        var fileName = $"locomo-voice-{DateTime.UtcNow:yyyy-MM-dd}.log";
                        var fullPath = Path.Combine(_logDirectory, fileName);
                        await File.AppendAllTextAsync(fullPath, message + Environment.NewLine, Encoding.UTF8);

                        var localPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "logs", fileName);
                        await File.AppendAllTextAsync(localPath, message + Environment.NewLine, Encoding.UTF8);
                    }
                    catch { }
                }
                else
                {
                    await Task.Delay(50);
                }
            }
        }

        public void Dispose()
        {
            _cts.Cancel();
            try { _writeTask.Wait(500); } catch { }
            _cts.Dispose();
        }
    }

    public class FileLogger : ILogger
    {
        private readonly string _categoryName;
        private readonly FileLoggerProvider _provider;

        public FileLogger(string categoryName, FileLoggerProvider provider)
        {
            _categoryName = categoryName;
            _provider = provider;
        }

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(LogLevel logLevel) => logLevel >= LogLevel.Debug;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter)
        {
            if (!IsEnabled(logLevel)) return;

            var timestamp = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff");
            var levelStr = logLevel.ToString().ToUpper().PadRight(5);
            var shortCat = _categoryName.Contains('.') ? _categoryName.Substring(_categoryName.LastIndexOf('.') + 1) : _categoryName;
            var message = formatter(state, exception);

            var logLine = $"[{timestamp}] [{levelStr}] [{shortCat}] {message}";
            if (exception != null)
            {
                logLine += $"{Environment.NewLine}Exception: {exception.GetType().Name}: {exception.Message}{Environment.NewLine}{exception.StackTrace}";
            }

            _provider.EnqueueMessage(logLine);
            System.Diagnostics.Debug.WriteLine(logLine);
        }
    }
}
