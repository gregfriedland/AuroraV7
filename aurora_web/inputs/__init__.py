"""Input feeds for Aurora Web."""

from .canvas_feed import CanvasFeed, Touch
from .audio_feed import AudioFeed, AudioInput, MockAudioFeed
from .music_analyzer_v2 import MusicAnalyzerV2, SourceDiscoveryV2
from .video_feed import VideoFeed, VideoInput, MockVideoFeed

__all__ = [
    "CanvasFeed",
    "Touch",
    "AudioFeed",
    "AudioInput",
    "MockAudioFeed",
    "MusicAnalyzerV2",
    "SourceDiscoveryV2",
    "VideoFeed",
    "VideoInput",
    "MockVideoFeed",
]
