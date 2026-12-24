using System;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using Microsoft.Extensions.Logging;
using LocomoVoice.Services;

namespace LocomoVoice
{
    public partial class MainWindow : Window
    {
        private readonly ILogger<MainWindow> _logger;
        private readonly ActionDispatcher _actionDispatcher;
        private readonly AppConfig _config;
        private readonly HttpClient _httpClient;
        private readonly AudioRecorder _audioRecorder;
        private readonly AudioPlayer _audioPlayer;
        private readonly VoiceWebSocketClient _wsClient;
        private readonly NotificationListener _notificationListener;

        private Storyboard? _glowAnimation;
        private GlobalHotkey? _globalHotkey;
        private CancellationTokenSource? _typewriterCts;
        private DynamicUIFlyout? _uiFlyout;

        private Point _mouseDownPos;
        private bool _isMouseDown = false;
        private bool _hasDragged = false;
        private string _currentState = "idle";
        private bool _enableGreeting = true;
        private bool _enableVerbalFiller = false;
        private bool _enableAutoListen = true;
        private bool _isAskingStandbyConfirmation = false;

        public MainWindow(
            AppConfig config,
            ILogger<MainWindow> logger,
            AudioRecorder audioRecorder,
            AudioPlayer audioPlayer,
            VoiceWebSocketClient wsClient,
            NotificationListener notificationListener,
            ActionDispatcher actionDispatcher,
            HttpClient httpClient)
        {
            _config = config;
            _logger = logger;
            _audioRecorder = audioRecorder;
            _audioPlayer = audioPlayer;
            _wsClient = wsClient;
            _notificationListener = notificationListener;
            _actionDispatcher = actionDispatcher;
            _httpClient = httpClient;

            _enableAutoListen = _config.VoiceSettings.AutoListen;

            InitializeComponent();
            Loaded += MainWindow_Loaded;
            Closing += MainWindow_Closing;
        }

        private async void MainWindow_Loaded(object sender, RoutedEventArgs e)
        {
            _logger.LogInformation("[MainWindow] Inisialisasi UI MainWindow (Posisi & Event Handlers)");
            var desktopArea = SystemParameters.WorkArea;
            this.Left = desktopArea.Right - this.Width - 40;
            this.Top = desktopArea.Bottom - 260;

            _glowAnimation = (Storyboard)this.Resources["GlowAnimation"];
            _glowAnimation?.Begin();

            // Hook Audio Recorder Events
            _audioRecorder.RecordingFinished += AudioRecorder_RecordingFinished;
            _audioRecorder.InitialSilenceExpired += AudioRecorder_InitialSilenceExpired;

            // Hook Audio Player Events
            _audioPlayer.PlaybackStarted += () => Dispatcher.Invoke(() => SetVisualState("speaking"));
            _audioPlayer.PlaybackFinished += () => Dispatcher.Invoke(OnPlaybackFinished);
            _audioPlayer.SentencePlaybackStarted += (sentence, seq) => Dispatcher.Invoke(() => StartTypewriter(sentence, seq));

            // Hook WebSocket Events
            _wsClient.StateChanged += WsClient_StateChanged;
            _wsClient.TranscriptionReceived += WsClient_TranscriptionReceived;
            _wsClient.AudioChunkReceived += WsClient_AudioChunkReceived;
            _wsClient.TurnCompleted += WsClient_TurnCompleted;
            _wsClient.TelemetryReceived += WsClient_TelemetryReceived;
            _wsClient.ErrorOccurred += WsClient_ErrorOccurred;
            _wsClient.ConnectionStatusChanged += WsClient_ConnectionStatusChanged;
            _wsClient.UiRenderRequested += WsClient_UiRenderRequested;

            await _wsClient.ConnectAsync();

            // Inisialisasi Global Hotkey (Ctrl + Shift + Space)
            var helper = new WindowInteropHelper(this);
            _globalHotkey = new GlobalHotkey();
            _globalHotkey.HotkeyPressed += GlobalHotkey_Pressed;
            
            bool registered = _globalHotkey.Register(helper.Handle, GlobalHotkey.MOD_CONTROL | GlobalHotkey.MOD_SHIFT, 0x20);
            if (!registered)
            {
                _globalHotkey.Register(helper.Handle, 0, 0x78); // VK_F9 Fallback
            }

            // Inisialisasi Notification Listener (WinRT)
            _notificationListener.NotificationReceived += (appName, title, body) =>
            {
                Dispatcher.Invoke(() =>
                {
                    _logger.LogInformation("[MainWindow] Inbound WinRT Notification: {App} - {Title}", appName, title);
                });
            };
            await _notificationListener.InitializeAsync();

            // Putar Boot Greeting jika aktif
            if (_enableGreeting)
            {
                _ = Task.Run(PlayBootGreetingAsync);
            }
        }

        private async Task PlayBootGreetingAsync()
        {
            try
            {
                await Task.Delay(500);
                var resp = await _httpClient.GetAsync($"{_config.Gateway.HttpUrl}/voice/greeting?project_code=locomo-factory");
                if (resp.IsSuccessStatusCode)
                {
                    var audioBytes = await resp.Content.ReadAsByteArrayAsync();
                    if (audioBytes.Length > 0)
                    {
                        string greetingSentence = "Halo, Locomo Agent OS siap membantu.";
                        if (resp.Headers.TryGetValues("X-Greeting-Text", out var textVals))
                        {
                            var rawText = System.Linq.Enumerable.FirstOrDefault(textVals);
                            if (!string.IsNullOrWhiteSpace(rawText))
                            {
                                greetingSentence = Uri.UnescapeDataString(rawText);
                            }
                        }
                        _audioPlayer?.EnqueueAudio(audioBytes, greetingSentence, 1, "mp3");
                    }
                }
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "[MainWindow] Gagal memuat sapaan audio");
            }
        }

        public void SetVisualState(string state)
        {
            if (_currentState == state) return;
            _currentState = state;
            _logger.LogDebug("[MainWindow] Visual State -> {State}", state);

            switch (state)
            {
                case "idle":
                    OrbRing.Stroke = (Brush)FindResource("IdleBrush");
                    GlowEffect.Color = ((SolidColorBrush)FindResource("IdleBrush")).Color;
                    MicIcon.Foreground = (Brush)FindResource("TextPrimaryBrush");
                    StatusLabel.Text = "Siap (Klik / Ctrl+Shift+Space)";
                    break;

                case "listening":
                    OrbRing.Stroke = (Brush)FindResource("ListeningBrush");
                    GlowEffect.Color = ((SolidColorBrush)FindResource("ListeningBrush")).Color;
                    MicIcon.Foreground = (Brush)FindResource("ListeningBrush");
                    StatusLabel.Text = "Mendengarkan...";
                    break;

                case "transcribing":
                case "thinking":
                    OrbRing.Stroke = (Brush)FindResource("ThinkingBrush");
                    GlowEffect.Color = ((SolidColorBrush)FindResource("ThinkingBrush")).Color;
                    MicIcon.Foreground = (Brush)FindResource("ThinkingBrush");
                    StatusLabel.Text = "Berpikir...";
                    break;

                case "speaking":
                    OrbRing.Stroke = (Brush)FindResource("SpeakingBrush");
                    GlowEffect.Color = ((SolidColorBrush)FindResource("SpeakingBrush")).Color;
                    MicIcon.Foreground = (Brush)FindResource("SpeakingBrush");
                    StatusLabel.Text = "Berbicara...";
                    break;
            }
        }

        private void StartTypewriter(string sentence, int seq)
        {
            _typewriterCts?.Cancel();
            _typewriterCts = new CancellationTokenSource();
            var token = _typewriterCts.Token;

            _ = Task.Run(async () =>
            {
                var cleanSentence = sentence.Trim();
                var prefix = "🤖 ";
                var displayed = prefix;
                
                int charDelayMs = Math.Clamp(1800 / Math.Max(cleanSentence.Length, 1), 22, 45);

                for (int i = 0; i < cleanSentence.Length; i++)
                {
                    if (token.IsCancellationRequested) break;
                    displayed += cleanSentence[i];
                    var snapshot = displayed + " ▌";
                    
                    Dispatcher.Invoke(() =>
                    {
                        SubtitleText.Text = snapshot;
                    });

                    try
                    {
                        await Task.Delay(charDelayMs, token);
                    }
                    catch
                    {
                        break;
                    }
                }

                if (!token.IsCancellationRequested)
                {
                    Dispatcher.Invoke(() =>
                    {
                        SubtitleText.Text = prefix + cleanSentence;
                    });
                }
            }, token);
        }

        private void OnPlaybackFinished()
        {
            if (_isAskingStandbyConfirmation)
            {
                _ = Task.Run(async () =>
                {
                    await Task.Delay(400);
                    Dispatcher.Invoke(() =>
                    {
                        StartSmartListening(isAutoPrompt: true, timeoutSeconds: 5);
                    });
                });
                return;
            }

            if (_enableAutoListen && _currentState != "listening")
            {
                _ = Task.Run(async () =>
                {
                    await Task.Delay(500);
                    Dispatcher.Invoke(() =>
                    {
                        StartSmartListening(isAutoPrompt: true, timeoutSeconds: 6);
                    });
                });
            }
            else
            {
                SetVisualState("idle");
            }
        }

        private void GlobalHotkey_Pressed()
        {
            Dispatcher.Invoke(() =>
            {
                _logger.LogInformation("[MainWindow] Global Hotkey Dipicu (Ctrl+Shift+Space)");
                _isAskingStandbyConfirmation = false;
                ToggleVoiceInteraction();
            });
        }

        public void ToggleVoiceInteraction()
        {
            if (_audioPlayer != null && _audioPlayer.IsPlaying)
            {
                _logger.LogInformation("[MainWindow] Interupsi suara aktif oleh pengguna");
                _isAskingStandbyConfirmation = false;
                _typewriterCts?.Cancel();
                _audioPlayer.Stop();
                _wsClient?.SendCancelAsync();
                SetVisualState("idle");
                SubtitleText.Text = "Interupsi suara selesai.";
                return;
            }

            if (_currentState == "idle")
            {
                _isAskingStandbyConfirmation = false;
                StartSmartListening(isAutoPrompt: false, timeoutSeconds: 7);
            }
            else if (_currentState == "listening")
            {
                _isAskingStandbyConfirmation = false;
                SoundEffects.PlayStopChime();
                _audioRecorder?.StopRecording();
            }
        }

        public void StartSmartListening(bool isAutoPrompt = false, int timeoutSeconds = 6)
        {
            _typewriterCts?.Cancel();
            SetVisualState("listening");

            if (!isAutoPrompt)
            {
                SoundEffects.PlayStartChime();
            }

            if (isAutoPrompt)
            {
                SubtitleText.Text = "Mendengarkan respon Anda...";
            }
            else
            {
                SubtitleText.Text = "Silakan bicara...";
            }

            _audioRecorder?.StartRecording(timeoutSeconds);
        }

        private void AudioRecorder_InitialSilenceExpired()
        {
            _logger.LogInformation("[MainWindow] VAD Timeout tercapai. Status Konfirmasi: {IsAsking}", _isAskingStandbyConfirmation);

            if (!_isAskingStandbyConfirmation)
            {
                if (_enableAutoListen)
                {
                    _isAskingStandbyConfirmation = true;
                    _ = Task.Run(async () =>
                    {
                        try
                        {
                            var resp = await _httpClient.GetAsync($"{_config.Gateway.HttpUrl}/voice/standby-prompt");
                            if (resp.IsSuccessStatusCode)
                            {
                                var audioBytes = await resp.Content.ReadAsByteArrayAsync();
                                if (audioBytes.Length > 0)
                                {
                                    string text = "Ada yang bisa saya bantu lagi, Bos?";
                                    if (resp.Headers.TryGetValues("X-Standby-Prompt", out var vals))
                                    {
                                        var raw = System.Linq.Enumerable.FirstOrDefault(vals);
                                        if (!string.IsNullOrWhiteSpace(raw)) text = Uri.UnescapeDataString(raw);
                                    }
                                    _audioPlayer?.EnqueueAudio(audioBytes, text, 1, "mp3");
                                    return;
                                }
                            }
                        }
                        catch { }

                        Dispatcher.Invoke(() =>
                        {
                            SetVisualState("idle");
                            SubtitleText.Text = "Mode siaga.";
                        });
                    });
                }
                else
                {
                    Dispatcher.Invoke(() =>
                    {
                        _isAskingStandbyConfirmation = false;
                        SetVisualState("idle");
                        SubtitleText.Text = "Mode siaga.";
                    });
                }
            }
            else
            {
                _isAskingStandbyConfirmation = false;
                Dispatcher.Invoke(() =>
                {
                    SetVisualState("idle");
                    SubtitleText.Text = "Mode siaga. Klik bola atau tekan Ctrl+Shift+Space untuk bicara.";
                });
            }
        }

        private async void AudioRecorder_RecordingFinished(byte[] wavBytes)
        {
            _isAskingStandbyConfirmation = false;
            try
            {
                if (_wsClient != null && _wsClient.IsConnected)
                {
                    Dispatcher.Invoke(() =>
                    {
                        if (_currentState == "listening")
                        {
                            SoundEffects.PlayStopChime();
                            SetVisualState("thinking");
                            StatusLabel.Text = "Mentranskripsikan...";
                        }
                    });

                    _logger.LogInformation("[MainWindow] Mengirim {Length} bytes audio ke Gateway WebSocket", wavBytes.Length);
                    await _wsClient.SendAudioChunkAsync(wavBytes, 0, wavBytes.Length);
                    await _wsClient.SendEndOfSpeechAsync();
                }
                else
                {
                    _logger.LogWarning("[MainWindow] WebSocket tidak terhubung saat audio selesai direkam.");
                    Dispatcher.Invoke(() =>
                    {
                        SubtitleText.Text = "Gateway terputus. Klik kanan untuk hubungkan ulang.";
                        SetVisualState("idle");
                    });
                }
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "[MainWindow] Error mengirim audio ke WebSocket");
                Dispatcher.Invoke(() =>
                {
                    SubtitleText.Text = $"Error kirim audio: {ex.Message}";
                    SetVisualState("idle");
                });
            }
        }

        private void WsClient_StateChanged(string state)
        {
            Dispatcher.Invoke(() => SetVisualState(state));
        }

        private void WsClient_TranscriptionReceived(string text, double confidence)
        {
            Dispatcher.Invoke(() =>
            {
                if (!string.IsNullOrWhiteSpace(text))
                {
                    _logger.LogInformation("[MainWindow] Transkripsi Diterima: \"{Text}\" (conf: {Conf:F2})", text, confidence);
                    _typewriterCts?.Cancel();
                    SubtitleText.Text = $"🗣️ \"{text}\"";

                    // Eksekusi kapabilitas dinamis via ActionDispatcher
                    _actionDispatcher.DispatchSpeech(text, (actionKey, payload) =>
                    {
                        if (actionKey == "open_task_hub")
                        {
                            _ = ShowTaskMenuAsync();
                        }
                    });
                }
            });
        }

        private void WsClient_AudioChunkReceived(byte[] audioBytes, string format, string sentence, int seq)
        {
            _audioPlayer?.EnqueueAudio(audioBytes, sentence, seq, format);
        }

        private void WsClient_TurnCompleted(string fullText)
        {
            Dispatcher.Invoke(() =>
            {
                if (_audioPlayer == null || !_audioPlayer.IsPlaying)
                {
                    StartTypewriter(fullText, 1);
                    SetVisualState("idle");
                }
            });
        }

        private void WsClient_TelemetryReceived(TelemetryMetrics metrics)
        {
            Dispatcher.Invoke(() =>
            {
                _logger.LogInformation("[MainWindow] Telemetri: STT={Stt:F2}s, LLM={Llm:F2}s, TTS={Tts:F2}s, Total={Tot:F2}s ({Model})",
                    metrics.SttLatencySeconds, metrics.LlmLatencySeconds, metrics.TtsFirstChunkSeconds, metrics.TotalTurnSeconds, metrics.LlmModel);

                TelemetryText.Text = $"⚡ STT: {metrics.SttLatencySeconds:F2}s | LLM: {metrics.LlmLatencySeconds:F2}s | TTS: {metrics.TtsFirstChunkSeconds:F2}s | Total: {metrics.TotalTurnSeconds:F2}s ({metrics.LlmModel})";
                TelemetryText.Visibility = Visibility.Visible;
            });
        }

        private void WsClient_ErrorOccurred(string errorMessage)
        {
            Dispatcher.Invoke(() =>
            {
                _logger.LogWarning("[MainWindow] Error WebSocket: {Msg}", errorMessage);
                SubtitleText.Text = $"⚠️ {errorMessage}";
            });
        }

        private void WsClient_ConnectionStatusChanged(bool isConnected)
        {
            Dispatcher.Invoke(() =>
            {
                _logger.LogInformation("[MainWindow] Status Koneksi Gateway -> {Status}", isConnected ? "ONLINE" : "OFFLINE");
                if (isConnected)
                {
                    StatusLabel.Text = "Terhubung";
                    SubtitleText.Text = "LocomoVoice siap digunakan.";
                    SetVisualState("idle");
                }
                else
                {
                    StatusLabel.Text = "Terputus";
                    SubtitleText.Text = $"Menghubungkan ke {_config.Gateway.WsUrl}...";
                    SetVisualState("idle");
                }
            });
        }

        private void WsClient_UiRenderRequested(string payload, string rendererType)
        {
            Dispatcher.Invoke(async () =>
            {
                _logger.LogInformation("[MainWindow] Render UI Flyout Dipicu ({Type})", rendererType);
                if (_uiFlyout == null || !_uiFlyout.IsLoaded)
                {
                    _uiFlyout = new DynamicUIFlyout();
                    _uiFlyout.Left = this.Left - 420;
                    _uiFlyout.Top = this.Top - 250;
                    _uiFlyout.Show();
                }

                if (rendererType == "adaptive_card")
                {
                    _uiFlyout.RenderAdaptiveCard(payload, (submitPayload) =>
                    {
                        _logger.LogInformation("[MainWindow] Input Form UI disubmit: {Payload}", submitPayload);
                        _wsClient?.SendTextPromptAsync($"[UI_FORM_SUBMIT] {submitPayload}");
                    });
                }
                else if (rendererType == "webview2")
                {
                    await _uiFlyout.RenderWebViewAsync(payload);
                }
            });
        }

        public async Task ShowTaskMenuAsync()
        {
            try
            {
                _logger.LogInformation("[MainWindow] Memuat daftar tugas dari Gateway");
                var resp = await _httpClient.GetAsync($"{_config.Gateway.HttpUrl}/productivity/tasks?limit=5");
                string cardJson;
                if (resp.IsSuccessStatusCode)
                {
                    var jsonStr = await resp.Content.ReadAsStringAsync();
                    using var doc = JsonDocument.Parse(jsonStr);
                    var root = doc.RootElement;
                    var taskItems = new StringBuilder();

                    if (root.TryGetProperty("tasks", out var tasksElem) && tasksElem.GetArrayLength() > 0)
                    {
                        foreach (var t in tasksElem.EnumerateArray())
                        {
                            var title = t.TryGetProperty("title", out var titleProp) ? titleProp.GetString() ?? "-" : "-";
                            var priority = t.TryGetProperty("priority", out var p) ? p.GetString() : "NORMAL";
                            var status = t.TryGetProperty("status", out var s) ? s.GetString() : "PENDING";

                            var safeTitle = title.Replace("\"", "\\\"").Replace("\n", " ");
                            taskItems.Append($@"
                            {{
                                ""type"": ""Container"",
                                ""items"": [
                                    {{ ""type"": ""TextBlock"", ""text"": ""📌 {safeTitle}"", ""weight"": ""Bolder"", ""wrap"": true }},
                                    {{ ""type"": ""TextBlock"", ""text"": ""Status: {status} | Priority: {priority}"", ""size"": ""Small"", ""isSubtle"": true }}
                                ],
                                ""separator"": true
                            }},");
                        }
                        if (taskItems.Length > 0 && taskItems[taskItems.Length - 1] == ',')
                        {
                            taskItems.Length--;
                        }
                    }
                    else
                    {
                        taskItems.Append(@"
                        {
                            ""type"": ""TextBlock"",
                            ""text"": ""Tidak ada task aktif saat ini. Semuanya beres!"",
                            ""isSubtle"": true,
                            ""wrap"": true
                        }");
                    }

                    cardJson = $@"{{
                        ""$schema"": ""http://adaptivecards.io/schemas/adaptive-card.json"",
                        ""type"": ""AdaptiveCard"",
                        ""version"": ""1.3"",
                        ""body"": [
                            {{
                                ""type"": ""TextBlock"",
                                ""text"": ""📋 Locomo Task Hub"",
                                ""size"": ""Large"",
                                ""weight"": ""Bolder"",
                                ""color"": ""Accent""
                            }},
                            {taskItems}
                        ]
                    }}";
                }
                else
                {
                    cardJson = @"{
                        ""$schema"": ""http://adaptivecards.io/schemas/adaptive-card.json"",
                        ""type"": ""AdaptiveCard"",
                        ""version"": ""1.3"",
                        ""body"": [
                            { ""type"": ""TextBlock"", ""text"": ""📋 Locomo Task Hub"", ""size"": ""Large"", ""weight"": ""Bolder"" },
                            { ""type"": ""TextBlock"", ""text"": ""Belum dapat terhubung ke Task Gateway."", ""color"": ""Attention"" }
                        ]
                    }";
                }

                await Dispatcher.InvokeAsync(() =>
                {
                    if (_uiFlyout == null || !_uiFlyout.IsLoaded)
                    {
                        _uiFlyout = new DynamicUIFlyout();
                        _uiFlyout.Left = this.Left - 420;
                        _uiFlyout.Top = this.Top - 250;
                        _uiFlyout.Show();
                    }
                    _uiFlyout.RenderAdaptiveCard(cardJson, (result) => { });
                });
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "[MainWindow] Gagal membuka Task Menu");
            }
        }

        private void ChatHeadGrid_PreviewMouseLeftButtonDown(object sender, MouseButtonEventArgs e)
        {
            Window_MouseLeftButtonDown(sender, e);
        }

        private void ChatHeadGrid_PreviewMouseMove(object sender, MouseEventArgs e)
        {
            Window_MouseMove(sender, e);
        }

        private void ChatHeadGrid_PreviewMouseLeftButtonUp(object sender, MouseButtonEventArgs e)
        {
            Window_MouseLeftButtonUp(sender, e);
        }

        private void MenuToggleVoice_Click(object sender, RoutedEventArgs e)
        {
            ToggleVoiceInteraction();
        }

        private void MenuCancel_Click(object sender, RoutedEventArgs e)
        {
            _logger.LogInformation("[MainWindow] Audio dihentikan oleh pengguna");
            _audioPlayer?.Stop();
            SubtitleText.Text = "Audio dihentikan.";
            SetVisualState("idle");
        }

        private void Window_MouseLeftButtonDown(object sender, MouseButtonEventArgs e)
        {
            _isMouseDown = true;
            _hasDragged = false;
            _mouseDownPos = e.GetPosition(this);
            this.CaptureMouse();
        }

        private void Window_MouseMove(object sender, MouseEventArgs e)
        {
            if (_isMouseDown)
            {
                var currentPos = e.GetPosition(this);
                if (Math.Abs(currentPos.X - _mouseDownPos.X) > 4 || Math.Abs(currentPos.Y - _mouseDownPos.Y) > 4)
                {
                    _hasDragged = true;
                    this.DragMove();
                }
            }
        }

        private void Window_MouseLeftButtonUp(object sender, MouseButtonEventArgs e)
        {
            if (_isMouseDown)
            {
                this.ReleaseMouseCapture();
                _isMouseDown = false;

                if (!_hasDragged)
                {
                    ToggleVoiceInteraction();
                }
            }
        }

        private void MenuAutoListen_Click(object sender, RoutedEventArgs e)
        {
            _enableAutoListen = MenuAutoListen.IsChecked;
        }

        private void MenuGreeting_Click(object sender, RoutedEventArgs e)
        {
            _enableGreeting = MenuGreeting.IsChecked;
        }

        private void MenuVerbalFiller_Click(object sender, RoutedEventArgs e)
        {
            _enableVerbalFiller = MenuVerbalFiller.IsChecked;
        }

        private async void MenuReconnect_Click(object sender, RoutedEventArgs e)
        {
            SubtitleText.Text = $"Menghubungkan ulang ke {_config.Environment} ({_config.Gateway.WsUrl})...";
            await (_wsClient?.ConnectAsync() ?? Task.CompletedTask);
        }

        private void MenuDashboard_Click(object sender, RoutedEventArgs e)
        {
            MessageBox.Show("Dashboard Manajemen Proyek Locomo Agent OS akan dibuka di sini.", "Dashboard Proyek", MessageBoxButton.OK, MessageBoxImage.Information);
        }

        private void MenuSettings_Click(object sender, RoutedEventArgs e)
        {
            MessageBox.Show(
                $"Konfigurasi LocomoVoice (v12):\n" +
                $"- Environment: {_config.Environment} (Auto-Configured)\n" +
                $"- Gateway REST: {_config.Gateway.HttpUrl}\n" +
                $"- Gateway WebSocket: {_config.Gateway.WsUrl}\n" +
                $"- Wake Word: {_config.VoiceSettings.WakeWord}\n" +
                $"- Audio Capture: WASAPI Shared Mode 16kHz (F2-01)\n" +
                $"- STT Engine: Faster-Whisper (Int8 CPU)\n" +
                $"- TTS Engine: Edge-TTS / Wyoming Piper\n" +
                $"- Auto-Listen Cerdas: {(_enableAutoListen ? "Aktif" : "Nonaktif")}\n" +
                $"- Sapaan Pembuka: {(_enableGreeting ? "Aktif" : "Nonaktif")}",
                "Pengaturan LocomoVoice",
                MessageBoxButton.OK,
                MessageBoxImage.Information
            );
        }

        private void MenuExit_Click(object sender, RoutedEventArgs e)
        {
            Application.Current.Shutdown();
        }

        private void MainWindow_Closing(object? sender, System.ComponentModel.CancelEventArgs e)
        {
            _logger.LogInformation("[MainWindow] Aplikasi ditutup. Membersihkan resources.");
            _uiFlyout?.Close();
            _typewriterCts?.Cancel();
            _globalHotkey?.Dispose();
            _audioRecorder?.Dispose();
            _audioPlayer?.Dispose();
            _wsClient?.Dispose();
        }
    }
}
