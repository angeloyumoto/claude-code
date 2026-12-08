# Social Toolkit

Transcripts, downloads and analytics for YouTube, TikTok, Instagram, Reddit and Facebook, all in one place.
It runs on your own computer and opens in your web browser. No account, no subscription, nothing to pay.

| What you want | Where |
|---|---|
| Transcript of a YouTube, TikTok, Instagram, Facebook or X video | **Transcripts** tab |
| A Reddit post as text, with its top comments (or the transcript, if it's a video) | **Transcripts** tab |
| Download videos (or just the audio) from YouTube, TikTok, Instagram, Reddit, Facebook, X and 1,000+ other sites | **Download** tab |
| Numbers for one video or post: views, likes, comments, shares, saves | **Analytics** tab |
| Every post on a channel, profile or subreddit compared, with outliers highlighted | **Analytics** tab |

---

## 1. Start it

You need **Python 3.10 or newer** (3.12 is recommended). The first start takes a few minutes because it
installs what the app needs (about 700 MB on disk, half of it for the free AI transcriber). After that it starts in seconds.

### Windows

1. Install Python from [python.org/downloads](https://www.python.org/downloads/).
   On the first screen of the installer, tick **"Add python.exe to PATH"**.
2. Unzip the `social-toolkit` folder to a permanent place that OneDrive doesn't sync, for example
   `C:\social-toolkit` (the app installs about 700 MB of files inside this folder).
3. Double-click **`Start-Windows.bat`**.
   If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.

### Mac

1. Install Python from [python.org/downloads](https://www.python.org/downloads/) (or `brew install python`).
2. Move the `social-toolkit` folder to your home folder (not Desktop or Documents if they sync to iCloud:
   the app installs about 700 MB of files inside this folder).
3. Right-click **`Start-Mac.command`** and choose **Open**, then **Open** again.
   (A plain double-click works from then on. If macOS still refuses, open
   **System Settings → Privacy & Security** and click **Open Anyway**.)

### Linux

```bash
./start.sh
```

A black window opens and shows progress, then your browser opens the app at an address like
`http://127.0.0.1:8765`. **Keep the black window open while you use the app**; close it to quit.

---

## 2. Use it

You can paste many links at once (one per line) in the Transcripts and Download tabs.
Jobs run in the background, so you can switch tabs while they work.

### Transcripts

- **YouTube** uses the video's captions, so it's instant. If a video has none, the audio is transcribed with AI.
- **TikTok, Instagram, Facebook, X** use the platform's captions when there are any, otherwise the audio is
  transcribed with AI (see *AI transcription* below).
- **Reddit** gives you the post's title, text and its top comments (choose how many). Video posts are transcribed.
- Each result shows the word count, length and speaking speed (words per minute).
- **Copy**, save as **.txt** or **.srt** (subtitles), or tick **Timestamps** to see when each line is said.
- **Translate if it's in another language**: YouTube captions can be translated to the language you pick.
  AI transcripts can only be translated to English.
- **Always use AI** ignores the platform's captions (useful when auto-captions are poor).

### Download

- **Best MP4** works on every phone, computer and editing app. **Maximum quality** can be 4K but may
  use formats some older editors can't open.
- **Audio only** saves an MP3 or M4A.
- Tick **Allow whole playlists / profiles** to download several videos from a playlist, channel or
  TikTok profile link.
- Files go to `Downloads/Social Toolkit` unless you change it in Settings.

### Analytics

Paste either:

- **A video or post link** to see its views, likes, comments, shares and saves (whatever the platform shows).
- **A channel, profile or subreddit link** to compare its posts:
  followers, average and median views, average engagement, posts per week, and **outliers**
  (posts with at least twice the median views). The chart shows every post from oldest to newest;
  outliers are in blue. Hover or use the arrow keys to read each bar, click to open the post.

The table under the chart can be sorted by any column. Tick posts (or click **Select outliers**) and then:

- **Transcribe selected** sends them to the Transcripts tab. Handy for studying what made a video take off.
- **Download selected** sends them to the Download tab.
- **CSV** opens in Excel or Google Sheets; **JSON** has every number the app collected.

What each platform gives you:

| Platform | Channel / profile | Notes |
|---|---|---|
| YouTube | Subscribers, total views; views of each video (Videos, Shorts or Live tab) | Likes and comments need **Deep scan** (slower) or a free **YouTube API key** (fast and exact). Without either, upload dates are approximate. |
| TikTok | Followers, total likes, video count; views, likes, comments, shares and saves of each video | TikTok sometimes blocks the video list. Try again later, or use your browser login. |
| Instagram | Followers, post count; likes, comments and plays of each post | Without login, Instagram only shows the latest 12 posts. Log in (Settings) to scan more. |
| Reddit | Subreddit members and how many are online; upvotes, comments and upvote ratio per post; the best hours to post | Pick **Top/Hot/New** and the time range. Reddit user profiles work too. |
| Facebook | Single videos and reels only | Facebook pages and profiles can't be analyzed (Facebook hides them from tools like this). |

---

## 3. Settings

Everything you enter is saved only on this computer, in the app's `data` folder.

**AI transcription** is used when a video has no captions.

- **On this computer** (default): free and private. The first time, it downloads a model (about 500 MB for
  the recommended *Small* model). A 10-minute video takes roughly 1 to 5 minutes, depending on your computer.
- **Groq**: very fast (a 10-minute video in a few seconds) with a generous free tier.
  Create a free key at [console.groq.com](https://console.groq.com/keys) and paste it in.
- **OpenAI**: paid per minute of audio. Needs a key from [platform.openai.com](https://platform.openai.com/api-keys).

**Use my browser login.** Instagram, Facebook, some TikToks and age-restricted YouTube videos only work when
you're logged in. Pick the browser you're logged in with and the app borrows that login.

- On Windows, Chrome and Edge lock their login data while they're open. **Firefox** works best, or:
- Upload a **cookies.txt** file: install a browser extension such as *Get cookies.txt LOCALLY*, open
  Instagram (or the site you need) while logged in, export, and upload the file in Settings.
- Your login only goes to the site it belongs to. Using a spare account for heavy Instagram scanning is wise:
  scanning hundreds of profiles in a row can get an account temporarily limited.

**YouTube API key** (optional, free) makes YouTube channel analytics exact and fast, with likes, comments and
exact dates for hundreds of videos in seconds:

1. Go to [console.cloud.google.com](https://console.cloud.google.com/), create a project.
2. Open **APIs & Services → Library**, search **YouTube Data API v3**, click **Enable**.
3. Open **APIs & Services → Credentials → Create credentials → API key**. Copy it into Settings.

The free quota covers thousands of videos a day.

---

## 4. What it can't do

- **Private numbers.** Watch time, retention, impressions, click-through rate, revenue and audience
  demographics are only visible to the account owner inside YouTube Studio, TikTok Studio or Instagram
  Insights. No outside tool can get these for someone else's account. This app shows everything that's public.
- **Private accounts and deleted posts.**
- **Facebook pages and profiles** (single Facebook videos and reels work).
- **Exact numbers on old posts can lag**: platforms round big numbers (e.g. "1.2M") and update counts with a delay.

Please download only what you have the right to use, and respect each platform's terms. The app is for
personal research, transcripts and backups.

---

## 5. If something goes wrong

Most errors show a plain explanation and a suggestion right under them. Common ones:

| Problem | Fix |
|---|---|
| "Sign in to confirm you're not a bot" (YouTube) | Settings → Use my browser login → pick your browser. |
| Instagram says login required, or only 12 posts | Settings → Use my browser login (or upload cookies.txt). |
| "Could not copy Chrome cookie database" (Windows) | Close Chrome completely, use Firefox, or upload a cookies.txt file. |
| A site that used to work suddenly fails | Close the black window and start the app again: it checks for fixes to the download engine once a day. |
| AI transcription is slow | Choose a smaller model (Settings → Model → *Base*), or use a free Groq key. |
| AI transcription won't install or start | Use a free Groq key instead (Settings → AI transcription → Groq). |
| The app won't start after updating Python | Delete the `.venv` folder inside `social-toolkit` and start again. |
| The browser didn't open | Open the address shown in the black window, e.g. `http://127.0.0.1:8765`. |

To start completely fresh, delete the `data` folder (this removes your settings, keys and saved login file).

---

## For the technically curious

- Built with Python ([yt-dlp](https://github.com/yt-dlp/yt-dlp), youtube-transcript-api, faster-whisper,
  FastAPI) and a plain HTML/JavaScript page. The server only listens on `127.0.0.1`, so nothing on your network
  or the internet can reach it.
- Run it yourself: `python run.py` (options: `--no-browser`, `--skip-install`).
- Run the tests: `pip install -r requirements-dev.txt`, then `pytest`.
- Your settings are in `data/settings.json`, a saved login file (if you upload one) in `data/cookies.txt`,
  and AI models in `data/models`. Don't share the `data` folder: it contains your keys and login.
