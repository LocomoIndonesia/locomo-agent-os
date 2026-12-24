using System;
using System.Runtime.InteropServices;
using System.Windows.Interop;

namespace LocomoVoice.Services
{
    public class GlobalHotkey : IDisposable
    {
        [DllImport("user32.dll")]
        private static extern bool RegisterHotKey(IntPtr hWnd, int id, uint fsModifiers, uint vk);

        [DllImport("user32.dll")]
        private static extern bool UnregisterHotKey(IntPtr hWnd, int id);

        public const uint MOD_ALT = 0x0001;
        public const uint MOD_CONTROL = 0x0002;
        public const uint MOD_SHIFT = 0x0004;
        public const uint MOD_WIN = 0x0008;
        public const uint MOD_NOREPEAT = 0x4000;

        private const int WM_HOTKEY = 0x0312;
        private IntPtr _windowHandle;
        private HwndSource? _source;
        private int _currentId = 9000;

        public event Action? HotkeyPressed;

        public bool Register(IntPtr windowHandle, uint modifiers, uint virtualKey)
        {
            _windowHandle = windowHandle;
            _source = HwndSource.FromHwnd(_windowHandle);
            _source?.AddHook(HwndHook);

            return RegisterHotKey(_windowHandle, _currentId, modifiers | MOD_NOREPEAT, virtualKey);
        }

        private IntPtr HwndHook(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam, ref bool handled)
        {
            if (msg == WM_HOTKEY && wParam.ToInt32() == _currentId)
            {
                HotkeyPressed?.Invoke();
                handled = true;
            }
            return IntPtr.Zero;
        }

        public void Unregister()
        {
            if (_windowHandle != IntPtr.Zero)
            {
                UnregisterHotKey(_windowHandle, _currentId);
                _source?.RemoveHook(HwndHook);
                _windowHandle = IntPtr.Zero;
            }
        }

        public void Dispose()
        {
            Unregister();
        }
    }
}
