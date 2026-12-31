"""Symbol zeichnen: Wandtaster mit vier Tasten, eine leuchtet. Braucht Pillow."""

from pathlib import Path

from PIL import Image, ImageDraw

TARGET = Path(__file__).parent.parent / "custom_components/hue_taster/brand"
S = 2048  # groß zeichnen, sauber verkleinern


def draw() -> Image.Image:
    image = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    left, right, top, bottom = 430, S - 430, 90, S - 90
    pen.rounded_rectangle((left, top, right, bottom), 250, fill="#3D4F5F")
    gap, pad = 44, 80
    height = (bottom - top - 2 * pad - 3 * gap) / 4
    for index, color in enumerate(("#F4F6F8", "#FFB020", "#F4F6F8", "#F4F6F8")):
        y = top + pad + index * (height + gap)
        pen.rounded_rectangle((left + pad, y, right - pad, y + height), 130, fill=color)
    return image


if __name__ == "__main__":
    TARGET.mkdir(exist_ok=True)
    icon = draw()
    icon.resize((256, 256), Image.LANCZOS).save(TARGET / "icon.png", optimize=True)
    icon.resize((512, 512), Image.LANCZOS).save(TARGET / "icon@2x.png", optimize=True)
