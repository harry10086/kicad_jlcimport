"""Build Windows multi-resolution icon.ico from source images in resources/ or resources/icons/."""

import os
import re
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES_DIR = os.path.join(ROOT_DIR, "resources")
ICONS_DIR = os.path.join(RES_DIR, "icons")
TARGET_ICO = os.path.join(RES_DIR, "icon.ico")
STANDARD_SIZES = [16, 24, 32, 48, 64, 128, 256]

# Automatic environment resolution for Pillow
try:
    from PIL import Image
except ImportError:
    # 1. Try re-executing with the project's .venv if available
    venv_py = os.path.join(ROOT_DIR, ".venv", "Scripts", "python.exe")
    if os.path.isfile(venv_py) and os.path.abspath(sys.executable).lower() != os.path.abspath(venv_py).lower():
        import subprocess

        res = subprocess.run([venv_py, os.path.abspath(__file__)] + sys.argv[1:])
        sys.exit(res.returncode)

    # 2. Try auto-installing Pillow
    import subprocess

    print("Installing Pillow dependency...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "Pillow"])
    from PIL import Image


def collect_native_icons() -> dict[int, Image.Image]:
    """Search resources/ and resources/icons/ for size-specific images."""
    found: dict[int, Image.Image] = {}

    search_dirs = [ICONS_DIR, RES_DIR]
    for d in search_dirs:
        if not os.path.isdir(d):
            continue
        for fname in os.listdir(d):
            if not fname.lower().endswith(".png"):
                continue
            if fname.lower() in ("icon_toolbar.png", "icon.png"):
                continue
            fpath = os.path.join(d, fname)

            # Match patterns like icon_16.png, icon-32.png, 48x48.png, icon32.png
            m = re.search(r"(?:icon[_-]?)?(\d+)(?:x\1)?\.png$", fname, re.IGNORECASE)
            if m:
                sz = int(m.group(1))
                try:
                    img = Image.open(fpath).convert("RGBA")
                    found[sz] = img
                    print(f"Found native {sz}x{sz} icon: {fpath}")
                except Exception as e:
                    print(f"Failed loading {fpath}: {e}")

    return found


def build_icon():
    os.makedirs(ICONS_DIR, exist_ok=True)
    native_icons = collect_native_icons()

    # Load master image (resources/icon.png)
    base_png_path = os.path.join(RES_DIR, "icon.png")
    if not os.path.isfile(base_png_path):
        print("Error: resources/icon.png not found!")
        sys.exit(1)

    master_img = Image.open(base_png_path).convert("RGBA")
    master_w, master_h = master_img.size
    print(f"Loaded master icon: {base_png_path} ({master_w}x{master_h})")

    if master_w == master_h and master_w not in native_icons:
        native_icons[master_w] = master_img

    # Build standard Windows icon resolutions
    final_images: dict[int, Image.Image] = {}
    for sz in STANDARD_SIZES:
        if sz in native_icons:
            # Use user's native pixel-perfect artwork
            final_images[sz] = native_icons[sz].resize((sz, sz), Image.Resampling.LANCZOS)
        else:
            # Clean downsampling from master image
            final_images[sz] = master_img.resize((sz, sz), Image.Resampling.LANCZOS)

    # Base image for ICO format should be at least 256x256
    base_256 = final_images.get(256) or master_img.resize((256, 256), Image.Resampling.LANCZOS)

    # Save multi-resolution Windows ICO containing 16, 24, 32, 48, 64, 128, 256
    ico_sizes = [(sz, sz) for sz in STANDARD_SIZES]
    base_256.save(TARGET_ICO, format="ICO", sizes=ico_sizes)
    print(f"Saved multi-resolution Windows ICO ({len(ico_sizes)} sizes) to {TARGET_ICO}")

    # Generate KiCad toolbar icon (24x24) if not manually provided
    tb_png = os.path.join(RES_DIR, "icon_toolbar.png")
    if 24 in final_images and not os.path.isfile(tb_png):
        final_images[24].save(tb_png, "PNG")

    # Sync into package source resources
    pkg_res = os.path.join(ROOT_DIR, "src", "kicad_jlcimport", "resources")
    os.makedirs(pkg_res, exist_ok=True)
    import shutil

    shutil.copy2(TARGET_ICO, os.path.join(pkg_res, "icon.ico"))
    shutil.copy2(base_png_path, os.path.join(pkg_res, "icon.png"))
    shutil.copy2(base_png_path, os.path.join(ROOT_DIR, "src", "kicad_jlcimport", "icon.png"))
    if os.path.isfile(tb_png):
        shutil.copy2(tb_png, os.path.join(pkg_res, "icon_toolbar.png"))

    print("All icon assets generated and synchronized successfully!")


if __name__ == "__main__":
    build_icon()
