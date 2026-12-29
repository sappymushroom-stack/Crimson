"""Kiln: Crimson's AI video studio.  `crimson studio` opens it (http://127.0.0.1:7788).

  __main__.py  the small web server: uploads, prices, jobs, looks, joining clips
  page.html    the whole page; it draws each model's form from the settings fal.ai publishes for that model

The videos are made on fal.ai (FAL_KEY in .env, paid per video), so no models are stored on this Mac.
Nothing is bought until the price has been shown and he presses Make. Files are in data/studio/ (gitignored).
Looks: Claude studies example clips or pictures and writes down the technique (line, colour, motion, light), never the
characters or story in them. Add a model by putting its fal id in TOOLS.
"""
TOOLS = {
    "Text to video": ["bytedance/seedance-2.6/flash/text-to-video", "bytedance/seedance-2.6/text-to-video",
                      "kling/v4.5-preview/text-to-video", "minimax/h3/text-to-video"],
    "Animate a picture": ["bytedance/seedance-2.6/flash/image-to-video", "bytedance/seedance-2.6/image-to-video",
                          "kling/v4.5-preview/image-to-video", "minimax/h3/image-to-video"],
    "Cast & references": ["minimax/h3/reference-to-video", "meta/muse-video-2/reference-to-video",
                          "bytedance/seedance-2.6/reference-to-video"],
    "Keyframes": ["blackforestlabs/flux-3-max/keyframes-to-video"],
    "Copy a movement": ["fal-ai/kling-video/v3/standard/motion-control"],
    "Talking & lip sync": ["veed/fabric-2.0", "fal-ai/sync-lipsync/v2"],
    "Edit a video": ["alibaba/happy-wan/edit-video", "minimax/h3-max/relight", "veed/reframe"],
    "Make it longer": ["alibaba/happy-wan/extend-video"],
    "Upscale": ["topaz/upscale/video/precision"],
    "Sound effects": ["mirelo-ai/sfx2.1/video-to-video"],
    "Pictures": ["bytedance/seedream/v5.5/text-to-image", "bytedance/seedream/v5.5/edit",
                 "google/nano-banana-3", "google/nano-banana-3/edit"],
    "Voice": ["fal-ai/minimax/speech-2.8-turbo", "elevenlabs/tts/eleven-v4"],
}
