using System;
using System.IO;
using System.Net.Http;
using System.Windows;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using LocomoVoice.Services;

namespace LocomoVoice
{
    public partial class App : Application
    {
        public static IServiceProvider ServiceProvider { get; private set; } = null!;

        protected override void OnStartup(StartupEventArgs e)
        {
            base.OnStartup(e);

            AppDomain.CurrentDomain.UnhandledException += (s, ev) =>
            {
                var ex = ev.ExceptionObject as Exception;
                var crashMsg = $"[FATAL UNHANDLED] {ex?.GetType().Name}: {ex?.Message}\n{ex?.StackTrace}";
                Console.WriteLine(crashMsg);
                try { File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "crash.log"), crashMsg + "\n"); } catch { }
            };

            this.DispatcherUnhandledException += (s, ev) =>
            {
                var crashMsg = $"[DISPATCHER UNHANDLED] {ev.Exception?.GetType().Name}: {ev.Exception?.Message}\n{ev.Exception?.StackTrace}";
                Console.WriteLine(crashMsg);
                try { File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "crash.log"), crashMsg + "\n"); } catch { }
                ev.Handled = false;
            };

            try
            {
                var services = new ServiceCollection();

                // 1. Config
                var appConfig = AppConfig.Load();
                services.AddSingleton(appConfig);

                // 2. Logging
                services.AddLogging(builder =>
                {
                    builder.SetMinimumLevel(LogLevel.Debug);
                    builder.AddConsole();
                    builder.AddProvider(new FileLoggerProvider());
                });

                // 3. HttpClient
                services.AddSingleton(new HttpClient { Timeout = TimeSpan.FromSeconds(6) });

                // 4. Services
                services.AddSingleton<AudioRecorder>();
                services.AddSingleton<AudioPlayer>();
                services.AddSingleton<VoiceWebSocketClient>();
                services.AddSingleton<NotificationListener>();
                services.AddSingleton<ActionDispatcher>();

                // 5. Views
                services.AddSingleton<MainWindow>();

                ServiceProvider = services.BuildServiceProvider();

                var logger = ServiceProvider.GetRequiredService<ILogger<App>>();
                logger.LogInformation("=================================================");
                logger.LogInformation("🚀 LocomoVoice App Starting (Env: {Env}, Gateway: {Gateway})", appConfig.Environment, appConfig.Gateway.HttpUrl);
                logger.LogInformation("=================================================");

                var mainWindow = ServiceProvider.GetRequiredService<MainWindow>();
                mainWindow.Show();
            }
            catch (Exception ex)
            {
                var err = $"[OnStartup FATAL] {ex.Message}\n{ex.StackTrace}";
                Console.WriteLine(err);
                try { File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "crash.log"), err + "\n"); } catch { }
                MessageBox.Show(err, "LocomoVoice Startup Error", MessageBoxButton.OK, MessageBoxImage.Error);
                Shutdown(-1);
            }
        }

        protected override void OnExit(ExitEventArgs e)
        {
            if (ServiceProvider is IDisposable disposable)
            {
                disposable.Dispose();
            }
            base.OnExit(e);
        }
    }
}
