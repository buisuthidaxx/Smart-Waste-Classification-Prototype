"""Make contact sheets (8 pages per image) so a person can label page types quickly."""
import csv
import sys
from pathlib import Path

from PIL import Image, ImageDraw

COLS, ROWS, CELL_W, CELL_H = 4, 2, 520, 720


def main(out_dir: Path):
    rows = list(csv.DictReader(open(out_dir / 'sample.csv', encoding='utf-8-sig')))
    sheet_dir = out_dir / 'sheets'
    sheet_dir.mkdir(exist_ok=True)
    per = COLS * ROWS
    for s in range(0, len(rows), per):
        sheet = Image.new('RGB', (COLS * CELL_W, ROWS * (CELL_H + 30)), 'white')
        draw = ImageDraw.Draw(sheet)
        for j, r in enumerate(rows[s:s + per]):
            img = Image.open(out_dir / 'pages' / f"{r['page_id']}.png")
            img.thumbnail((CELL_W - 10, CELL_H - 10))
            x, y = (j % COLS) * CELL_W, (j // COLS) * (CELL_H + 30)
            sheet.paste(img, (x + 5, y + 30))
            draw.rectangle([x, y, x + CELL_W - 1, y + 28], fill='black')
            draw.text((x + 8, y + 6), f"{r['page_id']}", fill='yellow')
        sheet.save(sheet_dir / f'sheet_{s // per + 1:02d}.png')
    print('sheets:', (len(rows) + per - 1) // per)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
