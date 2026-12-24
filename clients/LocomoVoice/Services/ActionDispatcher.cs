using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Microsoft.Extensions.Logging;

namespace LocomoVoice.Services
{
    public class CapabilityModel
    {
        public int Id { get; set; }
        public string CapabilityKey { get; set; } = "";
        public string Category { get; set; } = "";
        public string DisplayName { get; set; } = "";
        public string Description { get; set; } = "";
        public string Executor { get; set; } = "";
        public bool IsEnabled { get; set; }
        public Dictionary<string, JsonElement> Params { get; set; } = new();
    }

    public class ActionDispatcher
    {
        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        private const int SW_RESTORE = 9;

        private readonly ILogger<ActionDispatcher> _logger;
        private readonly HttpClient _httpClient;
        private readonly AppConfig _config;
        private List<CapabilityModel> _capabilities = new();

        public ActionDispatcher(ILogger<ActionDispatcher> logger, HttpClient httpClient, AppConfig config)
        {
            _logger = logger;
            _httpClient = httpClient;
            _config = config;

            _ = Task.Run(SyncCapabilitiesAsync);
        }

        public async Task SyncCapabilitiesAsync()
        {
            try
            {
                _logger.LogInformation("[ActionDispatcher] Menyinkronkan kapabilitas dinamis dari {GatewayUrl}/capabilities", _config.Gateway.HttpUrl);
                var resp = await _httpClient.GetAsync($"{_config.Gateway.HttpUrl}/capabilities");
                if (resp.IsSuccessStatusCode)
                {
                    var json = await resp.Content.ReadAsStringAsync();
                    using var doc = JsonDocument.Parse(json);
                    if (doc.RootElement.TryGetProperty("capabilities", out var capsElem))
                    {
                        var list = new List<CapabilityModel>();
                        foreach (var c in capsElem.EnumerateArray())
                        {
                            var cap = new CapabilityModel
                            {
                                Id = c.GetProperty("id").GetInt32(),
                                CapabilityKey = c.GetProperty("capability_key").GetString() ?? "",
                                Category = c.GetProperty("category").GetString() ?? "",
                                DisplayName = c.GetProperty("display_name").GetString() ?? "",
                                Description = c.TryGetProperty("description", out var d) ? d.GetString() ?? "" : "",
                                Executor = c.GetProperty("executor").GetString() ?? "",
                                IsEnabled = c.GetProperty("is_enabled").GetBoolean()
                            };

                            if (c.TryGetProperty("params", out var pElem) && pElem.ValueKind == JsonValueKind.Object)
                            {
                                foreach (var prop in pElem.EnumerateObject())
                                {
                                    cap.Params[prop.Name] = prop.Value.Clone();
                                }
                            }
                            list.Add(cap);
                        }
                        _capabilities = list;
                        _logger.LogInformation("[ActionDispatcher] Berhasil memuat {Count} kapabilitas dinamis dari PostgreSQL.", _capabilities.Count);
                    }
                }
                else
                {
                    _logger.LogWarning("[ActionDispatcher] Gagal memuat kapabilitas dari Gateway. Status: {StatusCode}", resp.StatusCode);
                }
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "[ActionDispatcher] Exception saat sync capabilities");
            }
        }

        public bool DispatchSpeech(string rawText, Action<string, string>? onSpecialAction = null)
        {
            if (string.IsNullOrWhiteSpace(rawText)) return false;
            var text = rawText.Trim();
            var cleanText = Regex.Replace(text, @"[?.!,;:""]+$", "").Trim();
            var lower = cleanText.ToLowerInvariant();

            _logger.LogInformation("[ActionDispatcher] Mengevaluasi perintah suara: \"{SpeechText}\" (Clean: \"{CleanText}\")", text, cleanText);

            // 1. Evaluasi terhadap kapabilitas dinamis dari database
            foreach (var cap in _capabilities.Where(c => c.IsEnabled))
            {
                if (!cap.Params.TryGetValue("triggers", out var trigElem)) continue;

                var triggers = new List<string>();
                if (trigElem.ValueKind == JsonValueKind.Array)
                {
                    foreach (var t in trigElem.EnumerateArray())
                    {
                        var s = t.GetString();
                        if (!string.IsNullOrEmpty(s)) triggers.Add(s);
                    }
                }

                foreach (var pattern in triggers)
                {
                    try
                    {
                        var match = Regex.Match(lower, pattern, RegexOptions.IgnoreCase);
                        if (match.Success)
                        {
                            string extracted = match.Groups.Count > 1 ? match.Groups[1].Value.Trim() : "";
                            extracted = Regex.Replace(extracted, @"[?.!,;:""]+$", "").Trim();
                            _logger.LogInformation("[ActionDispatcher] Match Regex! Cap='{CapKey}', Pattern='{Pattern}', Extracted='{Extracted}'", cap.CapabilityKey, pattern, extracted);

                            return ExecuteCapability(cap, extracted, text, onSpecialAction);
                        }
                    }
                    catch (Exception regexEx)
                    {
                        _logger.LogWarning("[ActionDispatcher] Regex pattern '{Pattern}' error: {Message}", pattern, regexEx.Message);
                    }
                }
            }

            // 2. Resilient Keyword Fallback (Toleransi Kesalahan STT Fonetik)
            if (lower.Contains("chrome") || lower.Contains("browser"))
            {
                _logger.LogInformation("[ActionDispatcher] Resilient Fallback -> Membuka Chrome Browser");
                return OpenBrowser("https://www.google.com");
            }

            if (lower.Contains("task") || lower.Contains("tugas") || lower.Contains("agenda"))
            {
                _logger.LogInformation("[ActionDispatcher] Resilient Fallback -> Membuka Task Hub");
                onSpecialAction?.Invoke("open_task_hub", "");
                return true;
            }

            if (lower.Contains("tutorial") || lower.Contains("cari") || lower.Contains("googling") || lower.Contains("ligogo"))
            {
                var query = Regex.Replace(cleanText, @"^(?:tutorial|cari|carikan|googling|browsing|muka|kukar|buka)\s*", "", RegexOptions.IgnoreCase);
                query = Regex.Replace(query, @"\s*(?:di\s+google|ligogo|google)$", "", RegexOptions.IgnoreCase).Trim();
                if (!string.IsNullOrEmpty(query))
                {
                    _logger.LogInformation("[ActionDispatcher] Resilient Fallback -> Pencarian Google: \"{Query}\"", query);
                    return OpenBrowser($"https://www.google.com/search?q={Uri.EscapeDataString(query)}");
                }
            }

            _logger.LogDebug("[ActionDispatcher] Tidak ada kapabilitas lokal yang cocok untuk: \"{Text}\"", text);
            return false;
        }

        private bool ExecuteCapability(CapabilityModel cap, string extracted, string rawText, Action<string, string>? onSpecialAction)
        {
            string cleanExtracted = Regex.Replace(extracted, @"[?.!,;:""]+$", "").Trim();

            switch (cap.Executor)
            {
                case "browser_search":
                    string urlTemplate = "https://www.google.com/search?q={query}";
                    if (cap.Params.TryGetValue("url_template", out var urlElem) && urlElem.ValueKind == JsonValueKind.String)
                    {
                        urlTemplate = urlElem.GetString() ?? urlTemplate;
                    }
                    var queryTarget = string.IsNullOrEmpty(cleanExtracted) ? "Locomo Agent OS" : cleanExtracted;
                    var searchUrl = urlTemplate.Replace("{query}", Uri.EscapeDataString(queryTarget));
                    return OpenBrowser(searchUrl);

                case "desktop_app":
                    string cleanTarget = cleanExtracted.ToLowerInvariant().Trim();

                    // Shortcut khusus browser
                    if (cleanTarget == "chrome" || cleanTarget == "google chrome" || cleanTarget == "browser")
                    {
                        return OpenBrowser("https://www.google.com");
                    }

                    if (cap.Params.TryGetValue("app_mappings", out var mapsElem) && mapsElem.ValueKind == JsonValueKind.Object)
                    {
                        if (mapsElem.TryGetProperty(cleanTarget, out var targetInfo))
                        {
                            var targetType = targetInfo.GetProperty("type").GetString();
                            if (targetType == "browser")
                            {
                                return OpenBrowser("https://www.google.com");
                            }
                            else if (targetType == "url")
                            {
                                return OpenBrowser(targetInfo.GetProperty("target").GetString() ?? "");
                            }
                            else if (targetType == "protocol")
                            {
                                return LaunchProcess(targetInfo.GetProperty("target").GetString() ?? "");
                            }
                            else if (targetType == "exe")
                            {
                                var exeName = targetInfo.GetProperty("exe").GetString() ?? cleanTarget;
                                return LaunchExecutable(exeName);
                            }
                        }
                    }
                    return LaunchExecutable(cleanTarget);

                case "shell_keystroke":
                    return TypeToAntigravity(cleanExtracted);

                case "dynamic_ui_flyout":
                    onSpecialAction?.Invoke("open_task_hub", cleanExtracted);
                    return true;

                default:
                    _logger.LogWarning("[ActionDispatcher] Executor '{Executor}' belum didukung.", cap.Executor);
                    return false;
            }
        }

        public bool OpenBrowser(string urlOrQuery = "")
        {
            try
            {
                _logger.LogInformation("[ActionDispatcher] Meluncurkan Browser/Google Search: \"{Target}\"", urlOrQuery);
                string chromeExe = ResolveChromePath();

                string arguments = "https://www.google.com";
                if (!string.IsNullOrEmpty(urlOrQuery))
                {
                    if (urlOrQuery.StartsWith("http://", StringComparison.OrdinalIgnoreCase) ||
                        urlOrQuery.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
                    {
                        arguments = urlOrQuery;
                    }
                    else
                    {
                        arguments = $"https://www.google.com/search?q={Uri.EscapeDataString(urlOrQuery)}";
                    }
                }

                var chromeProcesses = Process.GetProcessesByName("chrome");
                if (chromeProcesses.Length > 0)
                {
                    var startInfo = new ProcessStartInfo
                    {
                        FileName = chromeExe,
                        Arguments = $"\"{arguments}\"",
                        UseShellExecute = true
                    };
                    Process.Start(startInfo);

                    foreach (var p in chromeProcesses)
                    {
                        if (p.MainWindowHandle != IntPtr.Zero)
                        {
                            ShowWindow(p.MainWindowHandle, SW_RESTORE);
                            SetForegroundWindow(p.MainWindowHandle);
                            break;
                        }
                    }
                    _logger.LogInformation("[ActionDispatcher] Chrome Tab baru dibuka ({Arguments}) dan di-foreground", arguments);
                    return true;
                }
                else
                {
                    var startInfo = new ProcessStartInfo
                    {
                        FileName = chromeExe,
                        Arguments = $"--remote-debugging-port=9222 \"{arguments}\"",
                        UseShellExecute = true
                    };
                    Process.Start(startInfo);
                    _logger.LogInformation("[ActionDispatcher] Meluncurkan Chrome instance baru ({ChromeExe}) dengan CDP ({Arguments})", chromeExe, arguments);
                    return true;
                }
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "[ActionDispatcher] Gagal membuka Chrome via path khusus. Fallback ke default browser.");
                try
                {
                    if (!string.IsNullOrEmpty(urlOrQuery))
                    {
                        var fallbackUrl = urlOrQuery.StartsWith("http") ? urlOrQuery : $"https://www.google.com/search?q={Uri.EscapeDataString(urlOrQuery)}";
                        Process.Start(new ProcessStartInfo { FileName = fallbackUrl, UseShellExecute = true });
                        return true;
                    }
                }
                catch (Exception fEx)
                {
                    _logger.LogError(fEx, "[ActionDispatcher] Fallback default browser juga gagal.");
                }
                return false;
            }
        }

        public bool LaunchExecutable(string appName, string args = "")
        {
            try
            {
                _logger.LogInformation("[ActionDispatcher] Meluncurkan executable: \"{AppName}\" (args: \"{Args}\")", appName, args);
                string resolvedTarget = ResolveAppPath(appName);

                var startInfo = new ProcessStartInfo
                {
                    FileName = resolvedTarget,
                    Arguments = args,
                    UseShellExecute = true
                };
                Process.Start(startInfo);
                _logger.LogInformation("[ActionDispatcher] Berhasil mengeksekusi: {Target}", resolvedTarget);
                return true;
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "[ActionDispatcher] Gagal meluncurkan aplikasi '{AppName}'", appName);
                return false;
            }
        }

        public bool LaunchProcess(string targetUri)
        {
            try
            {
                _logger.LogInformation("[ActionDispatcher] Meluncurkan protocol URI: {Uri}", targetUri);
                Process.Start(new ProcessStartInfo { FileName = targetUri, UseShellExecute = true });
                return true;
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "[ActionDispatcher] Gagal meluncurkan URI: {Uri}", targetUri);
                return false;
            }
        }

        public bool TypeToAntigravity(string text)
        {
            try
            {
                _logger.LogInformation("[ActionDispatcher] Mengetik ke Antigravity/VSCode: \"{Text}\"", text);
                var procs = Process.GetProcessesByName("Code");
                var targetProc = procs.FirstOrDefault(p => p.MainWindowTitle.Contains("Antigravity") || p.MainWindowTitle.Contains("Visual Studio Code"));

                if (targetProc != null && targetProc.MainWindowHandle != IntPtr.Zero)
                {
                    ShowWindow(targetProc.MainWindowHandle, SW_RESTORE);
                    SetForegroundWindow(targetProc.MainWindowHandle);
                    System.Threading.Thread.Sleep(400);

                    var safeText = text.Replace("'", "''");
                    var script = $"$wshell = New-Object -ComObject wscript.shell; $wshell.SendKeys('{safeText}{{ENTER}}')";
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = "powershell",
                        Arguments = $"-NoProfile -Command \"{script}\"",
                        UseShellExecute = false,
                        CreateNoWindow = true
                    });

                    _logger.LogInformation("[ActionDispatcher] Keystroke berhasil diinjeksikan.");
                    return true;
                }
                _logger.LogWarning("[ActionDispatcher] Window Antigravity / Visual Studio Code tidak ditemukan.");
                return false;
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "[ActionDispatcher] Gagal mengetik ke Antigravity");
                return false;
            }
        }

        public static string ResolveChromePath()
        {
            var paths = new[]
            {
                @"C:\Program Files\Google\Chrome\Application\chrome.exe",
                @"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Google\Chrome\Application\chrome.exe"),
                "chrome.exe"
            };

            foreach (var p in paths)
            {
                if (p != "chrome.exe" && File.Exists(p)) return p;
            }
            return "chrome.exe";
        }

        private static string ResolveAppPath(string appName)
        {
            var clean = appName.ToLowerInvariant().Trim();
            if (clean == "code" || clean == "vscode" || clean == "vs code")
            {
                var paths = new[]
                {
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\Microsoft VS Code\Code.exe"),
                    @"C:\Program Files\Microsoft VS Code\Code.exe",
                    @"C:\Program Files (x86)\Microsoft VS Code\Code.exe",
                    "code.cmd",
                    "code"
                };
                foreach (var p in paths)
                {
                    if (File.Exists(p)) return p;
                }
            }
            else if (clean == "edge" || clean == "msedge")
            {
                return "msedge.exe";
            }
            return appName;
        }
    }
}
