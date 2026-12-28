# Clipper.ai for Windows and Mac

## Start on Windows
Needs 64-bit Windows 10 or 11 and an internet connection for the first start.
1. Download **ClipperAI-Windows.zip**. Right-click it, choose **Extract All**, and open the
   extracted folder. The app can't run from inside the zip.
2. Double-click **Start-Windows.bat**. If Windows shows "Windows protected your PC", choose
   **More info**, then **Run anyway**. Windows shows this for downloaded apps that aren't signed.
3. The first start downloads Python (if you don't have it), the app's packages and FFmpeg.
   This can take several minutes. Then the app opens at http://127.0.0.1:8642.
4. Keep the black window open while you use the app. Close it to stop.

## Start on Mac
1. Download **ClipperAI-Mac.zip**. Unzip the whole folder into Downloads. Keep its files together.
2. Double-click **Start.command**. If Finder won't launch it, open Terminal, type
   `bash ` (including the space), drag Start.command into Terminal, and press Return.
3. Leave that Terminal window running. The launcher opens the local studio in
   your browser at http://127.0.0.1:8642. Your existing Clip Watcher tabs can
   stay open. First launch downloads Python packages and FFmpeg with caption support
   through Homebrew. Internet and Homebrew are needed for setup.
4. Click **Try a sample clip**. Open **Queue**, then **Review edits → Refresh drafts**.
   Play or download the result. The included sample has supplied timed captions;
   your own videos use local speech recognition. Its model downloads on first use.

## Add subtitles to a finished video
1. In **Import**, keep **Add subtitles to my finished video** selected and drop in your
   video. For files above 512 MB, paste the file's path instead.
2. Choose the look. The preview beside the controls is drawn by the same renderer as
   the finished video.
   - **Font:** 9 included fonts, common Windows and Mac fonts, or your own .ttf/.otf file, plus size,
     letter spacing, bold, italic and ALL CAPS.
   - **Position:** top to bottom, left/center/right, or Custom to place it exactly.
   - **Colors:** text, outline, shadow and a see-through background box.
   - **Words and motion:** words on screen at once, spoken-word highlight, Fade and Pop.
3. Choose where subtitles go: on the video, in a separate YouTube subtitle file, or both.
4. Click **Add to queue**. In **Review edits**, fix any wrong words or timing, change the
   style, then **Render revised draft**. Restyling does not listen to the speech again.
5. Download the MP4 and the .srt file. In YouTube Studio, open the video's Subtitles page,
   choose Upload file, then With timing. Uploads from the **YouTube** tab attach the
   subtitle file for you unless you chose **On the video only**.

This mode never trims or crops. It keeps the video's resolution and frame rate, and does not
change the sound level. **Remember style** saves your choices for next time.
Automatic subtitles can mishear words, so read them before publishing.

## Your clips and recordings
Drop one or more MP4/MOV/MKV/TS/WebM/M4V files into Import, or paste local paths.
To import a single YouTube video, Short, or live link, paste it and select **Import video
from this YouTube link**. The app downloads it into the local job folder, then suggests
highlights for you to choose. A live broadcast finishes downloading when the broadcast
ends; this version does not generate highlights while it is still live. YouTube may
restrict some sources, and you should only use footage you have the right to edit.
For a long stream.ts or a file above 512 MB, use its path. Browser imports are held
in memory during transfer; use paths for large batches. There is no fixed number
of jobs. Input copies, previews and job records use disk space under
~/Movies/ClipperAI on Mac, or Videos\ClipperAI in your user folder on Windows.
Keep local path inputs in place until all their revisions finish.

Existing clips go straight to the editor. Full recordings get separate highlight
suggestions ranked by increases in audio intensity; this default doesn't interpret
the visuals. For transcript-based suggestions, enter an installed Ollama model name.
Pick individual highlights to render them. A YouTube or Twitch link supplies credit;
attach footage you can use. Play the source on your computer for long-footage review.

Full frame fits the whole source in a vertical canvas. Center crop fills the
portrait frame. The app trims quiet clip edges, normalizes audio, and can burn
timed captions into the MP4. Automatic captions and scores can be wrong.
All subtitle choices above also work for clips. In **Review edits**, change the style and
render a revised draft; the original preview remains available.
Check names, framing, and whether the highlight makes sense without context.
The current editor is optimized for footage with audio. For silent footage, turn
off captions and use Existing clips. Full recording discovery needs audio.

Move queued jobs to the front, follow progress, or retry an individual failure.
One worker processes video at a time so multiple encodes don't compete for your computer.
Progress percentages mark stages; time estimates use finished jobs, not an encoding
benchmark. Leave the app process and computer awake. Interrupted edits restart when
you reopen the app. No particular daily throughput has been validated.

## Revise a draft
Use one instruction at a time, for example:
- Keep the facecam
- Center crop
- Original shape
- Start at 5 seconds
- Trim to 20 seconds
- Replace "kay" with "Kai"

Each revision creates a new draft. You can record a commentary voiceover in the
browser; it starts at the beginning and lowers the original audio while it plays.
The clip length caps voiceover playback. Use your recording to add your perspective and preview captions after adding voiceover. Source footage
rights and the decision to publish remain yours.

Optional: install Ollama from https://ollama.com, start it and download a text
model appropriate for your computer. Enter the exact name shown by `ollama list` in
the model field. Clipper.ai asks the local model to interpret more edit commands,
suggest a script from the transcript, or pick moments in long recordings if enabled
at import. Model output is text and validated edit settings. The app never runs
model-generated shell commands. No paid AI key is required for the core editor.

## YouTube setup (only when ready)
1. Visit https://console.cloud.google.com/ and select or create your project.
2. Enable **YouTube Data API v3**. Configure the OAuth consent screen with your
   account as a test user if using testing mode. Under Credentials, create
   **OAuth client ID → Desktop app** and download the JSON file.
3. In the studio's **YouTube** tab, choose that JSON and click **Sign in with Google**.
   Use the browser consent screen. Confirm the channel name in the app.
4. Select reviewed drafts, edit titles and descriptions, and choose **Approve
   and upload**. The first batch uses private visibility. Check the private upload
   in YouTube Studio. Later uploads can be private, unlisted, public, or scheduled
   for a UTC time. A scheduled batch uses the same time for all selected clips.
5. Keep the app running during transfer. A saved YouTube video ID is reused if
   a later caption or visibility update fails. Review the displayed error and
   your YouTube Studio listings before retrying an interrupted transfer.

After connecting, you can save **Automatic posting for future drafts** in the YouTube
tab. Only new jobs queued after saving inherit this setting. A job marked Ready uploads
automatically with its source credit and chosen visibility; jobs needing review stay
local. Start with Private and check your channel before enabling Public. Automatic
uploads need a valid saved OAuth token; if it expires without a refresh token, the
draft stays in Needs review and you can reconnect. Changing the settings does not
publish already queued drafts.

Video and audio stay on your computer until you approve uploading. Google sign-in
uses a desktop OAuth client with the youtube.force-ssl scope (required by caption
track management). Google credentials and refresh tokens are local to
~/Movies/ClipperAI (Mac) or Videos\ClipperAI (Windows). Do not share that folder. To disconnect, revoke the app at
https://myaccount.google.com/permissions, close the studio, and remove token.json
from that folder. For API details, see https://developers.google.com/youtube/v3.

## Storage
Download any MP4 you want to keep independently. Browser-uploaded inputs are
saved once by file content in the sources subfolder. Clips from the same file
queued more than once may be flagged for review. This is exact-source detection,
not visual near-duplicate matching. Each draft has its own output folder.

## Fonts
The included fonts are licensed under the SIL Open Font License. Their licenses are in the
fonts folder. Check that you have the right to use any font you add yourself.
