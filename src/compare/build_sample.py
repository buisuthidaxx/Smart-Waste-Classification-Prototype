"""
Build the model-comparison test set from the real documents.

- Renders a stratified sample of pages (page 1 of every file + pages inside long files) to PNG.
- Writes outputs/model_compare/sample.csv: one row per page with its source file and page number.

usage: python src/compare/build_sample.py data_raw/Document_ outputs/model_compare
"""
import csv
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

MAX_SIDE = 1568          # long side in pixels: enough to read scans, keeps image tokens moderate
LONG_FILE_PAGES = 6      # files longer than this get extra sampled pages


def pick_pages(n: int):
    if n <= LONG_FILE_PAGES:
        return list(range(n))[:3]
    return sorted({0, 1, n // 3, n // 2, (2 * n) // 3, n - 1})


def save_image(img: Image.Image, out: Path):
    img = img.convert('RGB')
    scale = MAX_SIDE / max(img.size)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    img.save(out, 'PNG', optimize=True)
    return img.size


def main(src: Path, out_dir: Path):
    pages_dir = out_dir / 'pages'
    pages_dir.mkdir(parents=True, exist_ok=True)
    rows, k = [], 0
    for f in sorted(p for p in src.rglob('*') if p.is_file()):
        rel = f.relative_to(src)
        case = rel.parts[0]
        ext = f.suffix.lower()
        if ext == '.pdf':
            doc = pdfium.PdfDocument(str(f))
            for i in pick_pages(len(doc)):
                k += 1
                pid = f'p{k:03d}'
                img = doc[i].render(scale=2).to_pil()
                w, h = save_image(img, pages_dir / f'{pid}.png')
                rows.append({'page_id': pid, 'case': case, 'file': str(rel), 'page_no': i + 1,
                             'file_pages': len(doc), 'width': w, 'height': h})
        elif ext in ('.jpg', '.jpeg', '.png'):
            k += 1
            pid = f'p{k:03d}'
            w, h = save_image(Image.open(f), pages_dir / f'{pid}.png')
            rows.append({'page_id': pid, 'case': case, 'file': str(rel), 'page_no': 1,
                         'file_pages': 1, 'width': w, 'height': h})
        else:
            print('skip (not a document image):', rel)
    with open(out_dir / 'sample.csv', 'w', newline='', encoding='utf-8-sig') as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    print(f'{len(rows)} sample pages written to {pages_dir}')


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
