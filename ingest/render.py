"""Save page images, and debug images that show how well each cell was read."""

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

from core.models import Cell

DPI = 150
GREEN, RED = (0, 150, 60), (215, 30, 30)


def render_page(pdf: Path, pdf_page: int, out: Path, dpi: int = DPI) -> Path:
    """Save one page as a PNG."""
    document = pdfium.PdfDocument(pdf)
    try:
        image = document[pdf_page - 1].render(scale=dpi / 72).to_pil()
    finally:
        document.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, optimize=True)
    return out


def draw_debug(page_image: Path, cells: list[Cell], out: Path) -> Path:
    """Box every numeric cell: green when all three checks pass, red otherwise."""
    with Image.open(page_image) as opened:
        image = opened.convert("RGB")
    draw = ImageDraw.Draw(image)
    for cell in cells:
        if cell.value is None or cell.bbox is None:
            continue
        x0, x1 = cell.bbox.x0 * image.width, cell.bbox.x1 * image.width
        y0, y1 = cell.bbox.y0 * image.height, cell.bbox.y1 * image.height
        draw.rectangle(
            (x0 - 1, y0 - 1, x1 + 1, y1 + 1), outline=GREEN if cell.all_ok else RED
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)
    return out
