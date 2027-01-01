<div align="center">
  <img src="https://upload.wikimedia.org/wikipedia/commons/8/8a/Google_Gemini_logo.svg" alt="Google Gemini Logo" style="max-width: 100px; margin-bottom: 1em;" />
</div>

# Google GenAI Provider

Google's Gemini models offer excellent performance at competitive prices with strong multilingual support.

## Setup

1. **Get API Key**:

   - Go to [Google AI Studio](https://aistudio.google.com/app/apikey)
   - Create a new API key

2. **Set Environment Variable**:

Set **GOOGLE_API_KEY=AIza-your-api-key** in your CI/CD secret variables.

> Make sure the secret variable is sent to MegaLinter from your CI/CD workflow. Example in GitHub Action: `GOOGLE_API_KEY: ${{ secrets.GOOGLE_API_KEY }}`

3. **Configure MegaLinter**:

```yaml
LLM_ADVISOR_ENABLED: true
LLM_PROVIDER: google
LLM_MODEL_NAME: gemini-3.5-flash-lite
LLM_MAX_TOKENS: 1000
```

## Models

`gemini-3.5-flash-lite` is the default model: it is fast, and has a [free tier](https://aistudio.google.com/docs/pricing).

- **More capable models**, such as `gemini-3.8-flash`, think longer before they answer, and their thoughts count in `LLM_MAX_TOKENS`: increase it (for example to `8000`) if the answers are truncated, or if you get the error `google API returned no text (finishReason: MAX_TOKENS)`
- **`LLM_TEMPERATURE`** is sent only to the models older than Gemini 3.5: Google [deprecated it](https://aistudio.google.com/docs/whats-new-gemini-3.6#sampling-parameter-deprecation) for the later ones, which ignore it. Names without a version, such as `gemini-flash-latest`, are treated as recent models
- **`gemini-2.5-flash`**, the previous default model, is [deprecated](https://aistudio.google.com/docs/deprecations): Google answers with `gemini-3.5-flash-lite` instead. Update `LLM_MODEL_NAME` if you set it

## Official Model List

For the most up-to-date list of Gemini models and their capabilities, see the official Google documentation:

- [Google Gemini Model List](https://aistudio.google.com/docs/models)

## Configuration Options

### Basic Configuration

```yaml
LLM_PROVIDER: google
LLM_MODEL_NAME: gemini-3.5-flash-lite          # or gemini-3.8-flash
```

### Advanced Configuration

```yaml
# Custom settings (rarely needed)
GOOGLE_APPLICATION_CREDENTIALS: /path/to/service-account.json

# Custom API endpoint (proxy or gateway), with or without the /v1beta version segment
GOOGLE_BASE_URL: https://generativelanguage.googleapis.com
```

## Troubleshooting

### Common Issues

1. **"API key not valid"**

   - Verify API key format: `AIza...`
   - Check that Generative AI API is enabled
   - Ensure you're in a supported region

2. **"Quota exceeded"**

   - Check your quota limits in Google Cloud Console
   - Request quota increases if needed
   - Implement rate limiting

3. **"Model not found"**

   - Verify model name is correct
   - Check regional availability
   - Some models may require special access

### Debug Mode

```yaml
LOG_LEVEL: DEBUG
```
