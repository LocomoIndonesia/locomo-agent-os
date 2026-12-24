using System;
using System.Collections.Concurrent;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using NAudio.Wave;

namespace LocomoVoice.Services
{
    public class AudioPlayItem
    {
        public byte[] AudioBytes { get; set; } = Array.Empty<byte>();
        public string Sentence { get; set; } = "";
        public int Seq { get; set; } = 1;
        public string Format { get; set; } = "mp3";
    }

    public class AudioPlayer : IDisposable
    {
        private readonly BlockingCollection<AudioPlayItem> _playbackQueue = new();
        private CancellationTokenSource? _playCts;
        private Task? _playbackTask;
        private WaveOutEvent? _currentWaveOut;
        private bool _isPlaying;

        public bool IsPlaying => _isPlaying;

        public event Action? PlaybackStarted;
        public event Action? PlaybackFinished;
        public event Action<string, int>? SentencePlaybackStarted; // sentence, seq

        public AudioPlayer()
        {
            _playCts = new CancellationTokenSource();
            _playbackTask = Task.Run(() => PlaybackWorker(_playCts.Token));
        }

        public void EnqueueAudio(byte[] audioBytes, string sentence = "", int seq = 1, string format = "mp3")
        {
            if (audioBytes == null || audioBytes.Length == 0) return;
            _playbackQueue.Add(new AudioPlayItem
            {
                AudioBytes = audioBytes,
                Sentence = sentence,
                Seq = seq,
                Format = format
            });
        }

        public void Stop()
        {
            while (_playbackQueue.TryTake(out _)) { }

            try
            {
                if (_currentWaveOut != null && _currentWaveOut.PlaybackState == PlaybackState.Playing)
                {
                    _currentWaveOut.Stop();
                }
            }
            catch { }

            if (_isPlaying)
            {
                _isPlaying = false;
                PlaybackFinished?.Invoke();
            }
        }

        private void PlaybackWorker(CancellationToken ct)
        {
            while (!ct.IsCancellationRequested)
            {
                try
                {
                    var item = _playbackQueue.Take(ct);
                    if (item == null || item.AudioBytes.Length == 0) continue;

                    if (!_isPlaying)
                    {
                        _isPlaying = true;
                        PlaybackStarted?.Invoke();
                    }

                    if (!string.IsNullOrWhiteSpace(item.Sentence))
                    {
                        SentencePlaybackStarted?.Invoke(item.Sentence, item.Seq);
                    }

                    PlaySingleChunk(item.AudioBytes, ct);

                    if (_playbackQueue.Count == 0 && _isPlaying)
                    {
                        _isPlaying = false;
                        PlaybackFinished?.Invoke();
                    }
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    System.Diagnostics.Debug.WriteLine($"Playback error: {ex.Message}");
                    _isPlaying = false;
                    PlaybackFinished?.Invoke();
                }
            }
        }

        private void PlaySingleChunk(byte[] audioBytes, CancellationToken ct)
        {
            using var ms = new MemoryStream(audioBytes);
            WaveStream reader;

            try
            {
                reader = new StreamMediaFoundationReader(ms);
            }
            catch
            {
                try
                {
                    ms.Position = 0;
                    reader = new Mp3FileReader(ms);
                }
                catch
                {
                    ms.Position = 0;
                    reader = new WaveFileReader(ms);
                }
            }

            using (reader)
            using (var waveOut = new WaveOutEvent())
            {
                _currentWaveOut = waveOut;
                waveOut.Init(reader);
                waveOut.Play();

                while (waveOut.PlaybackState == PlaybackState.Playing && !ct.IsCancellationRequested)
                {
                    Thread.Sleep(20);
                }

                _currentWaveOut = null;
            }
        }

        public void Dispose()
        {
            Stop();
            _playCts?.Cancel();
            _playCts?.Dispose();
        }
    }
}
