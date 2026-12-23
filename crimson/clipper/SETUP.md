# Clipper bot: setup and day to day

It works right away with no accounts: it scouts trends, finds moments, edits Shorts and the weekly long video,
and posts them. Uploading (set up Dec 8 2026): Crimson uploads through YouTube Studio in its own Chrome
window, public right away, the moment you approve a clip (post-on-approve is on).

## 0. Browser uploading (done once)
```
crimson clips login            # sign in to YouTube in Crimson's uploader Chrome (its own profile)
crimson clips upload browser   # use it for every post
crimson clips post-on-approve on
```
The uploader Chrome uses `~/Library/Application Support/Crimson/clipper/chrome` and listens only on
127.0.0.1:9333. If Google signs it out, posting fails with a notification: run `crimson clips login` again.
If a post fails, `~/Library/Application Support/Crimson/clipper/work/studio-error.png` shows where it stopped.
`crimson clips upload manual` goes back to handing videos to you.

## 1. Tell it your channel (so it can learn from your views)
```
crimson clips channel https://www.youtube.com/@yourchannel
```
Without this (or step 2) the weekly review has no numbers to learn from.

## 2. Connect YouTube (optional, ~15 minutes)
1. Go to https://console.cloud.google.com, create a project (e.g. "Crimson Clips").
2. **APIs & Services → Library**: turn on **YouTube Data API v3** and **YouTube Analytics API**.
3. **APIs & Services → OAuth consent screen**: External, add your own Google account as a test user.
4. **Credentials → Create credentials → OAuth client ID → Desktop app**. Download the JSON and save it as
   `~/Crimson/data/clipper/client_secret.json` (don't paste it into chat).
5. Run `crimson clips connect`, pick the channel's Google account, allow access.

That gives the weekly review exact views, likes and watch-time (% watched), which makes it learn much better.

**Uploading through the API:** Google locks videos uploaded by a new, unaudited API project to *private*.
To post automatically, apply for the free YouTube API audit (search "YouTube API Services audit and quota
extension form"). Once approved: `crimson clips upload api`. (Browser uploading, step 0, avoids this.) Manual mode: at each posting time
the video, its thumbnail and a .txt with the title/description/tags land in `~/Movies/Crimson Clips/`, the
title and description are on your clipboard, and YouTube Studio opens. Upload, paste, done.

## Music
**Off since Dec 22 2026** (the owner doesn't want royalty-free tracks); `crimson clips music on` brings it back.
YouTube's licensed trending sounds can only be added in its phone app: Studio on a computer has no picker for
them, and a song mixed into the file gets a Content ID claim. When it's on:

When Claude thinks music fits a clip (its emotion, its audience), the bot mixes in a track from YouTube's own
Audio Library: "no attribution required" tracks only, so no copyright claims. It sits under the stream audio
and ducks when people talk. The library grows on its own (Application Support/Crimson/clipper/music/,
index in data/clipper/music.json); the weekly review learns which moods and genres work (`music_style`).

## Day to day
- "Crimson, show me the clip" / "post it now" / "approve it" / "scrap it".
- "Crimson, make some clips of Kai Cenat" / "make this week's long video".
- "Crimson, turn on auto posting for clips" (stops asking). "Pause the clipper" / "resume the clipper".
- "What's trending for the clips?" / "How's the clip channel doing?"
- Terminal: `crimson clips status | scout | make [streamer] | long | list | show [id] | approve [id] [--now] | reject [id] |
  stats | learn | auto on|off | pause | resume | per-day N | streamers | streamer add "Name" <url> [search words]`
- Weekly reports: `data/clipper/reports/`. Log: `logs/clipper.log`.

## The schedule (settings in data/clipper/settings.json)
- Trend scan once a day. Analytics checkup (stats + review) Sundays and Wednesdays at 4 AM.
- Shorts: keeps 6 ready ahead (`stock`), posts 3 every morning at 5:30 AM (`post_time`, `per-day N`): your
  approved clips first, then (auto mode) the best-scored ready ones. Short on stock at 5:30? The rest go out as
  soon as they're made. Approving a clip during the day still posts it right away.
- The Mac wakes at 3:55 AM (pmset repeat) and the bot holds off sleep until 6:10 AM.
- Long-form: built and posted on Saturday afternoons from the week's best moments.

## Fair warning about clipping
These streamers welcome clip channels, but YouTube can still put Content ID claims on clips (music playing in
the background is the usual cause) and its "reused content" rule can block monetization of channels that only
repost. The bot cuts from the streamers' own streams (never another clipper's edit), credits the streamer and
the stream in every description, and edits each clip (cut, hook, captions, layout), which is what YouTube
looks for. If a streamer ever asks clippers to stop, turn him off: `crimson clips streamer off "Name"`.
