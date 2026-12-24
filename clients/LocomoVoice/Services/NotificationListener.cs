using System;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.Extensions.Logging;
using Windows.Foundation.Metadata;
using Windows.UI.Notifications;
using Windows.UI.Notifications.Management;

namespace LocomoVoice.Services
{
    public class NotificationListener
    {
        private UserNotificationListener? _listener;
        private readonly HttpClient _httpClient;
        private readonly string _gatewayUrl;
        private readonly ILogger<NotificationListener>? _logger;
        private readonly ConcurrentDictionary<uint, DateTime> _recentNotifications = new();

        public UserNotificationListenerAccessStatus AccessStatus { get; private set; } = UserNotificationListenerAccessStatus.Unspecified;
        public event Action<string, string, string>? NotificationReceived; // appName, title, body

        public NotificationListener(AppConfig config, ILogger<NotificationListener>? logger = null)
        {
            _logger = logger;
            var baseUrl = config.Gateway.HttpUrl?.TrimEnd('/') ?? "http://localhost:8100";
            _gatewayUrl = $"{baseUrl}/notify/inbound";
            _httpClient = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        }

        public async Task<bool> InitializeAsync()
        {
            try
            {
                if (!ApiInformation.IsTypePresent("Windows.UI.Notifications.Management.UserNotificationListener"))
                {
                    Debug.WriteLine("[NotificationListener] UserNotificationListener API tidak didukung pada versi Windows ini.");
                    return false;
                }

                _listener = UserNotificationListener.Current;
                AccessStatus = await _listener.RequestAccessAsync();

                if (AccessStatus == UserNotificationListenerAccessStatus.Allowed)
                {
                    _listener.NotificationChanged += Listener_NotificationChanged;
                    Debug.WriteLine("[NotificationListener] Akses Notifikasi Diizinkan & Berhasil Berlangganan.");
                    
                    // Sinkronisasi notifikasi yang sudah ada di Action Center
                    _ = Task.Run(SyncExistingNotificationsAsync);
                    return true;
                }
                else
                {
                    Debug.WriteLine($"[NotificationListener] Akses Notifikasi Ditolak (Status: {AccessStatus}). Mohon izinkan akses notifikasi pada Windows Settings.");
                    return false;
                }
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[NotificationListener] Inisialisasi Gagal: {ex.Message}");
                return false;
            }
        }

        public async Task SyncExistingNotificationsAsync()
        {
            if (_listener == null || AccessStatus != UserNotificationListenerAccessStatus.Allowed) return;
            try
            {
                var notifs = await _listener.GetNotificationsAsync(NotificationKinds.Toast);
                if (notifs != null)
                {
                    foreach (var n in notifs)
                    {
                        ProcessNotification(n);
                    }
                }
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[NotificationListener] Gagal sync notifikasi eksisting: {ex.Message}");
            }
        }

        private void Listener_NotificationChanged(UserNotificationListener sender, UserNotificationChangedEventArgs args)
        {
            try
            {
                // Jangan proses notifikasi yang dihapus
                if (args.ChangeKind == UserNotificationChangedKind.Removed)
                {
                    return;
                }

                uint notifId = args.UserNotificationId;
                var notification = sender.GetNotification(notifId);
                if (notification != null)
                {
                    ProcessNotification(notification);
                }
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[NotificationListener] Error pemrosesan event notifikasi: {ex.Message}");
            }
        }

        private void ProcessNotification(UserNotification notification)
        {
            try
            {
                uint notifId = notification.Id;
                var now = DateTime.UtcNow;

                string appName = notification.AppInfo?.DisplayInfo?.DisplayName ?? "Windows System";
                string title = "";
                string body = "";

                var bindings = notification.Notification?.Visual?.Bindings;
                if (bindings != null)
                {
                    foreach (var b in bindings)
                    {
                        var textElements = b?.GetTextElements();
                        if (textElements != null && textElements.Count > 0)
                        {
                            if (string.IsNullOrEmpty(title))
                            {
                                title = textElements[0]?.Text?.Trim() ?? "";
                            }
                            if (textElements.Count > 1)
                            {
                                var parts = textElements.Skip(1)
                                                        .Select(t => t?.Text?.Trim())
                                                        .Where(t => !string.IsNullOrWhiteSpace(t));
                                body = string.Join(" | ", parts);
                            }
                            if (!string.IsNullOrEmpty(title) || !string.IsNullOrEmpty(body))
                                break;
                        }
                    }
                }

                if (string.IsNullOrWhiteSpace(title) && string.IsNullOrWhiteSpace(body))
                {
                    return;
                }

                // Anti-duplikasi berdasarkan hash konten dalam kurun waktu 5 detik
                var contentKey = (uint)(appName + "|" + title + "|" + body).GetHashCode();
                if (_recentNotifications.TryGetValue(contentKey, out var lastTime) && (now - lastTime).TotalSeconds < 5)
                {
                    return;
                }
                _recentNotifications[contentKey] = now;

                // Bersihkan cache yang lebih dari 60 detik
                foreach (var kvp in _recentNotifications)
                {
                    if ((now - kvp.Value).TotalSeconds > 60)
                    {
                        _recentNotifications.TryRemove(kvp.Key, out _);
                    }
                }

                // Trigger event lokal untuk WPF UI / Voice Agent
                NotificationReceived?.Invoke(appName, title, body);

                // Kirim ke Locomo Cognitive Gateway
                var payload = new
                {
                    app_name = appName,
                    title = title,
                    body = body,
                    timestamp = now.ToString("O")
                };

                var content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");
                _ = Task.Run(async () =>
                {
                    try
                    {
                        var resp = await _httpClient.PostAsync(_gatewayUrl, content);
                        Debug.WriteLine($"[NotificationListener] Inbound disalurkan ke Gateway: {appName} - {title} (Status: {resp.StatusCode})");
                    }
                    catch (Exception httpEx)
                    {
                        Debug.WriteLine($"[NotificationListener] Gagal kirim ke Gateway: {httpEx.Message}");
                    }
                });
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[NotificationListener] Error pemrosesan notifikasi: {ex.Message}");
            }
        }
    }
}
