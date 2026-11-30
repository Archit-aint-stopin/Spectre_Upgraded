SPECTRE REDESIGN - DESKTOP FILE BUNDLE

Extract the contents of this ZIP into your desktop application folder.
The resulting layout must be:

 desktop/
   main.py
   workers.py
   app_launcher.py       (existing file; do not replace)
   requirements.txt      (existing file; do not replace)
   ui/
     __init__.py
     conversation_view.py
     core_window.py
     floating_orb.py
     icons.py
     neural_sphere.py
     settings_view.py
     theme.py
   models/                (existing folder; keep)
   .venv/                 (existing folder; keep)

IMPORTANT:
1. Back up your existing desktop/main.py before extracting.
2. Do not replace app_launcher.py or requirements.txt.
3. Do not delete or move models/ or .venv/.
4. This bundle has not been runtime-tested on your PC.
5. First verify imports and launch; then test features one by one.
