"""Generate the original teal application icon at build time."""

import sys

from PIL import Image, ImageDraw


icon = Image.new("RGBA", (512, 512))
draw = ImageDraw.Draw(icon)
draw.rounded_rectangle((16, 16, 496, 496), 110, fill="#0f766e")
draw.rounded_rectangle((104, 135, 408, 377), 38, fill="#ecfeff")
draw.rounded_rectangle((137, 169, 240, 343), 16, fill="#14b8a6")
draw.rounded_rectangle((270, 169, 375, 238), 16, fill="#1d4ed8")
draw.rounded_rectangle((270, 274, 375, 343), 16, fill="#0f766e")
icon.save(sys.argv[1], sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
