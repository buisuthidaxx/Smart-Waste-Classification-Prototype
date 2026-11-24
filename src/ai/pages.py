"""Turn the files of one case (PDF pages and photos) into page images, in a stable order."""
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps

MAX_SIDE = 1568
IMAGE_EXT = {'.jpg', '.jpeg', '.png'}


@dataclass
class Page:
    file: str          # file name inside the case
    page_no: int       # 1-based
    image: Image.Image

    @property
    def ref(self):
        return f'{self.file} หน้า {self.page_no}'


def _fit(img: Image.Image) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert('RGB')
    s = MAX_SIDE / max(img.size)
    return img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS) if s < 1 else img


def case_pages(case_dir: Path):
    pages, skipped = [], []
    for f in sorted(p for p in Path(case_dir).rglob('*') if p.is_file()):
        ext = f.suffix.lower()
        if ext == '.pdf':
            doc = pdfium.PdfDocument(str(f))
            for i in range(len(doc)):
                pages.append(Page(f.name, i + 1, _fit(doc[i].render(scale=2).to_pil())))
        elif ext in IMAGE_EXT:
            pages.append(Page(f.name, 1, _fit(Image.open(f))))
        else:
            skipped.append(f.name)
    return pages, skipped
