# flux_frame_range.cmd - hscript run by Houdini (command-line argument) when FLUX launches
# Houdini without a scene. Sets the frame rate of the project (FLUX_FPS, Houdini's own when missing) and
# the FLUX default frame range (FLUX_FRAME_START / FLUX_FRAME_END, 1001-1050 when missing). The launcher sets these
# env vars (features/launcher/api.py).
# Houdini runs scripts/123.py only when it starts WITHOUT a file argument; this .cmd is one,
# so 123.py (FLUX autostart block = Houdini bridge server) is run here, as Houdini would.
python -c "import os, hou; p = next((c for c in (os.path.join(d, 'scripts', '123.py') for d in hou.houdiniPath()) if os.path.isfile(c)), None); p and exec(compile(open(p, encoding='utf-8').read(), p, 'exec'), {'__name__': '__main__'})"
python -c "import os, hou; s = int(os.environ.get('FLUX_FRAME_START') or 1001); e = int(os.environ.get('FLUX_FRAME_END') or 1050); fps = float(os.environ.get('FLUX_FPS') or hou.fps()); hou.setFps(fps); hou.playbar.setFrameRange(s, e); hou.playbar.setPlaybackRange(s, e); hou.setFrame(s); print('[FLUX] frame range %d-%d at %g fps' % (s, e, fps))"
