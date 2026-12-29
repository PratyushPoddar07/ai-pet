# Screen Pet for Windows

Double-click **Start.bat**. The first run creates a local Python environment and installs Pillow. Python must be installed and available as `python`.

Click the floating pet to open the question panel. Drag it to move it. Right-click for settings or Exit. Enter a Gemini API key using **API key**, or set the `GEMINI_API_KEY` environment variable before launching. The key entered in the panel stays in memory for this session. API usage may incur charges.

Ask a question and press Enter. The app briefly hides its windows, captures all monitors and sends the screenshot and question to the Gemini generateContent API. Answers appear in the panel. The default model is `gemini-2.5-flash`. Set `SCREEN_PET_MODEL` to another image-capable Gemini model if desired.

When Windows capture exclusion is available, the pet refreshes a local in-memory screenshot every five seconds while running. Right-click **Local screen refresh** to pause it. Each question captures a fresh image regardless of that setting. Screenshots are not saved by the app. They are sent to the API when you ask, so close sensitive content before asking. Protected windows may appear blank. Automatic refresh is disabled if capture exclusion is unavailable.


