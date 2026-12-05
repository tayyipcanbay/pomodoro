"""Career: the profile, the tracks, and what the career tools may read of the study data.

Writes go through app/services/records.py, like every other kind of record — same validation, same ownership
checks, same storage limit. This package holds the career-specific rules and the reads: the RenderCV
projection (profile.py), the track preferences (tracks.py), and the sharing scope (sharing.py).
"""
