using System;
using System.Diagnostics;
using System.Windows;
using System.Windows.Media.Animation;
using AdaptiveCards;
using AdaptiveCards.Rendering.Wpf;
using Microsoft.Web.WebView2.Wpf;
using System.Threading.Tasks;

namespace LocomoVoice
{
    public partial class DynamicUIFlyout : Window
    {
        private Action<string>? _onSubmitCallback;
        private WebView2? _webView;

        public DynamicUIFlyout()
        {
            InitializeComponent();
        }

        private void Window_Loaded(object sender, RoutedEventArgs e)
        {
            var sb = (Storyboard)this.Resources["SlideInAnimation"];
            sb.Begin();
        }

        public void CloseFlyout()
        {
            var sb = (Storyboard)this.Resources["SlideOutAnimation"];
            sb.Begin();
        }

        private void SlideOutAnimation_Completed(object sender, EventArgs e)
        {
            this.Close();
        }

        private void CloseButton_Click(object sender, RoutedEventArgs e)
        {
            CloseFlyout();
        }

        public void RenderAdaptiveCard(string jsonPayload, Action<string> onSubmit)
        {
            _onSubmitCallback = onSubmit;
            ContentHost.Children.Clear();

            try
            {
                AdaptiveCardParseResult parseResult = AdaptiveCard.FromJson(jsonPayload);
                if (parseResult.Card != null)
                {
                    AdaptiveCardRenderer renderer = new AdaptiveCardRenderer();
                    RenderedAdaptiveCard renderedCard = renderer.RenderCard(parseResult.Card);
                    
                    if (renderedCard.FrameworkElement != null)
                    {
                        renderedCard.OnAction += RenderedCard_OnAction;
                        ContentHost.Children.Add(renderedCard.FrameworkElement);
                    }
                }
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[DynamicUI] Gagal render AdaptiveCard: {ex.Message}");
            }
        }

        private void RenderedCard_OnAction(RenderedAdaptiveCard sender, AdaptiveActionEventArgs e)
        {
            if (e.Action is AdaptiveSubmitAction submitAction)
            {
                var inputData = sender.UserInputs.AsJson();
                var actionData = submitAction.DataJson;
                
                string finalPayload = $"{{\"action_data\": {actionData}, \"inputs\": {inputData}}}";
                _onSubmitCallback?.Invoke(finalPayload);
                CloseFlyout();
            }
        }

        public async Task RenderWebViewAsync(string urlOrHtml)
        {
            ContentHost.Children.Clear();
            _webView = new WebView2();
            _webView.Height = 400; // default height
            ContentHost.Children.Add(_webView);

            await _webView.EnsureCoreWebView2Async(null);

            if (urlOrHtml.StartsWith("http") || urlOrHtml.StartsWith("https"))
            {
                _webView.CoreWebView2.Navigate(urlOrHtml);
            }
            else
            {
                _webView.CoreWebView2.NavigateToString(urlOrHtml);
            }
        }
    }
}
