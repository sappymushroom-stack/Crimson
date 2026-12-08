"""Clipper bot: clips big streamers (IShowSpeed, Adin Ross, N3on, Kai Cenat...), edits them like the popular
clip channels do, and posts YouTube Shorts plus a weekly long-form video. Every week it reads how its own
videos did and rewrites its playbook: more of what beat the average, less of what flopped.

How it fits together:
  ytdl.py      yt-dlp: search YouTube, list a streamer's latest streams (YouTube, Kick, Twitch), read the
               "most replayed" heatmap, download audio, download just the seconds we need
  scout.py     what's going viral this week: other channels' top clips of each streamer on YouTube
               (and Instagram hashtags when a Facebook-login token allows it). Claude sums it up (trends.json)
  moments.py   finds the hot moments in a stream: loudness spikes + the heatmap, then Whisper on those windows
  director.py  Claude: picks the moments, plans each edit (cut, hook, title, description), plans the long-form
  editor.py    ffmpeg: 9:16 Shorts with clip-channel captions, 16:9 compilations, thumbnails
  youtube.py   the official YouTube API (OAuth): upload, and read our own stats
  learn.py     weekly review: our views vs our average, what won and what flopped -> playbook.json
  store.py     queue, settings, moment bank, playbook (data/clipper/)
  bot.py       make_shorts(), make_long(), approve/publish, and tick(): the scheduler the server runs

Only clips from the streamers' OWN streams/videos are used. Other channels' viral clips are only read as a
signal (what's hot, what titles work); their edits are never downloaded or reposted.

Run by hand:  .venv/bin/python -m crimson.clipper status | scout | make | long | show | approve | reject | learn ...
"""
