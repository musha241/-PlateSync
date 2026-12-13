import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.contrib.auth import get_user_model

User = get_user_model()

if User.objects.filter(is_superuser=True).exists():
    print("An initial admin already exists; skipping bootstrap.")
else:
    username = os.environ.get("PLATESYNC_ADMIN_USERNAME", "").strip()
    password = os.environ.get("PLATESYNC_ADMIN_PASSWORD", "")
    if not username and not password:
        print("Initial admin credentials are not configured; skipping bootstrap.")
    elif not username or not password:
        raise SystemExit(
            "Set both PLATESYNC_ADMIN_USERNAME and PLATESYNC_ADMIN_PASSWORD to create the initial admin."
        )
    else:
        User.objects.create_superuser(
            username=username,
            email=os.environ.get("PLATESYNC_ADMIN_EMAIL", ""),
            password=password,
        )
        print("Initial PlateSync admin created.")
