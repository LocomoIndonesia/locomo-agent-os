using System;
using System.IO;
using Microsoft.Extensions.Logging;
using NAudio.CoreAudioApi;
using NAudio.Wave;

namespace LocomoVoice.Services
{
    public class AudioRecorder : IDisposable
    {
        private readonly ILogger<AudioRecorder>? _logger;
        private IWaveIn? _waveIn;
        private MemoryStream? _memoryStream;
        private WaveFileWriter? _waveWriter;
        private bool _isRecording;

        // Smart VAD State & Thresholds (Calibrated to F2-01 Specification)
        private bool _speechDetected = false;
        private int _silentFrameCount = 0;
        private int _initialSilentFrameCount = 0;
        
        // 100ms per frame
        private const int MaxPostSpeechSilenceFrames = 12; // ~1.2 detik hening setelah pengguna bicara -> Trigger Kirim (F2-01)
        private int _maxInitialSilenceFrames = 80;        // ~8.0 detik hening sejak mic dibuka -> Auto-Standby timeout (F2-01)
        private const double SpeechThresholdRms = 0.015;   // Ambang batas suara mulai berbicara
        private const double SilenceThresholdRms = 0.009;  // Ambang batas keheningan

        public bool IsRecording => _isRecording;
        public bool SpeechDetected => _speechDetected;

        public event Action<byte[]>? AudioDataAvailable;
        public event Action<byte[]>? RecordingFinished; // Suara valid terkirim (WAV)
        public event Action? InitialSilenceExpired;      // Tidak ada suara dalam batas timeout

        public AudioRecorder(ILogger<AudioRecorder>? logger = null)
        {
            _logger = logger;
        }

        public void StartRecording(int timeoutSeconds = 8)
        {
            if (_isRecording) return;

            _logger?.LogInformation("[AudioRecorder] Memulai perekaman WASAPI (Timeout Awal: {Timeout}s)", timeoutSeconds);
            _maxInitialSilenceFrames = Math.Max(timeoutSeconds * 10, 30);
            _speechDetected = false;
            _silentFrameCount = 0;
            _initialSilentFrameCount = 0;
            _memoryStream = new MemoryStream();
            
            // 16kHz, 16-bit, Mono (Standar Whisper STT & F2-01)
            var targetFormat = new WaveFormat(16000, 16, 1);
            _waveWriter = new WaveFileWriter(_memoryStream, targetFormat);

            try
            {
                // F2-01: WASAPI Shared Mode (Non-exclusive, coexists with VoIP/Discord/WhatsApp)
                using var enumerator = new MMDeviceEnumerator();
                var defaultDevice = enumerator.GetDefaultAudioEndpoint(DataFlow.Capture, Role.Communications);
                var wasapi = new WasapiCapture(defaultDevice)
                {
                    ShareMode = AudioClientShareMode.Shared,
                    WaveFormat = targetFormat
                };
                _waveIn = wasapi;
                _logger?.LogInformation("[AudioRecorder] Inisialisasi WASAPI Shared Mode Capture Berhasil pada perangkat: {DeviceName}", defaultDevice.FriendlyName);
            }
            catch (Exception ex)
            {
                _logger?.LogWarning(ex, "[AudioRecorder] Gagal inisialisasi WASAPI. Melakukan fallback ke WaveInEvent.");
                _waveIn = new WaveInEvent
                {
                    WaveFormat = targetFormat,
                    BufferMilliseconds = 100
                };
            }

            _waveIn.DataAvailable += (s, e) =>
            {
                if (_waveWriter != null && e.BytesRecorded > 0)
                {
                    _waveWriter.Write(e.Buffer, 0, e.BytesRecorded);
                    
                    var chunk = new byte[e.BytesRecorded];
                    Array.Copy(e.Buffer, chunk, e.BytesRecorded);
                    AudioDataAvailable?.Invoke(chunk);

                    double rms = CalculateRms(e.Buffer, e.BytesRecorded);

                    if (!_speechDetected)
                    {
                        // Pengguna belum mulai bicara
                        if (rms >= SpeechThresholdRms)
                        {
                            _speechDetected = true;
                            _silentFrameCount = 0;
                            _logger?.LogInformation("[AudioRecorder] VAD: Suara mulai terdeteksi (RMS: {Rms:F4} >= {Threshold})", rms, SpeechThresholdRms);
                        }
                        else
                        {
                            _initialSilentFrameCount++;
                            if (_initialSilentFrameCount >= _maxInitialSilenceFrames)
                            {
                                _logger?.LogInformation("[AudioRecorder] VAD: Timeout keheningan awal tercapai ({Frames} frames). Menghentikan perekaman.", _initialSilentFrameCount);
                                StopWithoutSending();
                            }
                        }
                    }
                    else
                    {
                        // Pengguna sudah bicara, sekarang pantau jeda akhir kalimat
                        if (rms < SilenceThresholdRms)
                        {
                            _silentFrameCount++;
                            if (_silentFrameCount >= MaxPostSpeechSilenceFrames)
                            {
                                _logger?.LogInformation("[AudioRecorder] VAD: Jeda akhir kalimat terdeteksi ({Frames} frames hening). Menyelesaikan giliran bicara.", _silentFrameCount);
                                StopRecording();
                            }
                        }
                        else
                        {
                            _silentFrameCount = 0;
                        }
                    }
                }
            };

            _waveIn.RecordingStopped += (s, e) =>
            {
                _isRecording = false;
                _logger?.LogInformation("[AudioRecorder] Perangkat perekaman audio telah berhenti.");
            };

            try
            {
                _waveIn.StartRecording();
                _isRecording = true;
            }
            catch (Exception ex)
            {
                _logger?.LogError(ex, "[AudioRecorder] Gagal memulai perekaman audio");
                _isRecording = false;
            }
        }

        public void StopRecording()
        {
            if (!_isRecording) return;
            _logger?.LogInformation("[AudioRecorder] Menghentikan perekaman (Finalizing WAV bytes)");

            try
            {
                _waveIn?.StopRecording();
            }
            catch (Exception ex)
            {
                _logger?.LogWarning(ex, "[AudioRecorder] Peringatan saat memanggil StopRecording");
            }

            _isRecording = false;

            if (_waveWriter != null)
            {
                try
                {
                    _waveWriter.Flush();
                    _waveWriter.Dispose();
                    _waveWriter = null;
                }
                catch { }
            }

            if (_memoryStream != null)
            {
                var wavBytes = _memoryStream.ToArray();
                _memoryStream.Dispose();
                _memoryStream = null;

                if (wavBytes.Length > 44 && _speechDetected)
                {
                    _logger?.LogInformation("[AudioRecorder] Berhasil memproduksi buffer audio WAV ({Length} bytes). Menembakkan RecordingFinished.", wavBytes.Length);
                    RecordingFinished?.Invoke(wavBytes);
                }
                else
                {
                    _logger?.LogInformation("[AudioRecorder] Buffer audio kosong atau suara tidak terdeteksi ({Length} bytes).", wavBytes.Length);
                }
            }
        }

        public void StopWithoutSending()
        {
            if (!_isRecording) return;
            _logger?.LogInformation("[AudioRecorder] Menghentikan perekaman tanpa mengirim buffer (Timeout / Dibatalkan).");

            try
            {
                _waveIn?.StopRecording();
            }
            catch { }

            _isRecording = false;

            if (_waveWriter != null)
            {
                try { _waveWriter.Dispose(); _waveWriter = null; } catch { }
            }
            if (_memoryStream != null)
            {
                try { _memoryStream.Dispose(); _memoryStream = null; } catch { }
            }

            InitialSilenceExpired?.Invoke();
        }

        private double CalculateRms(byte[] buffer, int bytesRecorded)
        {
            double sum = 0;
            int sampleCount = bytesRecorded / 2;
            if (sampleCount == 0) return 0;

            for (int i = 0; i < bytesRecorded; i += 2)
            {
                short sample = (short)(buffer[i] | (buffer[i + 1] << 8));
                sum += sample * sample;
            }

            double meanSquare = sum / sampleCount;
            return Math.Sqrt(meanSquare) / 32768.0;
        }

        public void Dispose()
        {
            _isRecording = false;
            try { _waveIn?.StopRecording(); } catch { }
            try { _waveIn?.Dispose(); } catch { }
            try { _waveWriter?.Dispose(); } catch { }
            try { _memoryStream?.Dispose(); } catch { }
        }
    }
}
