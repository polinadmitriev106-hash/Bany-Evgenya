// Собирает Word-версию договора из docs/Договор … (редакция 2).md.
// В печатный документ идёт только текст договора: рабочие пометки до «# ТЕКСТ ДОГОВОРА»
// и разбор норм после него вырезаются.
//
// Запуск из корня проекта:
//   npm install docx          (один раз)
//   node tools/make_contract_docx.js
//   node tools/make_contract_docx.js docs/договор.md docs/договор.docx

const fs = require('fs');
const path = require('path');
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType,
  Table, TableRow, TableCell, WidthType, BorderStyle, ShadingType,
} = require('docx');

const ROOT = path.resolve(__dirname, '..');
const SRC = process.argv[2] || path.join(ROOT, 'docs', 'Договор на внутреннюю отделку бани (редакция 2).md');
const OUT = process.argv[3] || path.join(ROOT, 'docs', 'Договор на внутреннюю отделку бани (редакция 2).docx');

const FONT = 'Times New Roman';
const SIZE = 24; // 12 pt
const CONTENT_WIDTH = 9638; // A4 минус поля 2 см с каждой стороны

function clean(text) {
  return text
    .replace(/&emsp;/g, ' ')
    .replace(/\\([_*[\]`|])/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
}

function runs(text, base = {}) {
  const out = [];
  text.split(/\*\*/).forEach((part, i) => {
    if (!part) return;
    out.push(new TextRun({ text: clean(part), bold: i % 2 === 1 || base.bold, font: FONT, size: SIZE, color: '000000' }));
  });
  return out.length ? out : [new TextRun({ text: '', font: FONT, size: SIZE })];
}

function para(text, opts = {}) {
  return new Paragraph({
    children: runs(text, opts.run || {}),
    alignment: opts.align,
    spacing: { after: opts.after ?? 120, line: 276 },
  });
}

function rule() {
  return new Paragraph({
    children: [new TextRun({ text: '', font: FONT, size: SIZE })],
    spacing: { before: 60, after: 160 },
    border: { bottom: { style: BorderStyle.SINGLE, size: 6, space: 1, color: '999999' } },
  });
}

function heading(text, level) {
  return new Paragraph({
    children: runs(text, { bold: true }),
    heading: level === 1 ? HeadingLevel.HEADING_1 : HeadingLevel.HEADING_2,
    spacing: { before: level === 1 ? 280 : 220, after: 140 },
  });
}

function bullet(text) {
  return new Paragraph({
    children: runs(text),
    numbering: { reference: 'bullets', level: 0 },
    spacing: { after: 60, line: 276 },
  });
}

function cell(text, width, opts = {}) {
  return new TableCell({
    width: { size: width, type: WidthType.DXA },
    shading: opts.header ? { type: ShadingType.CLEAR, fill: 'EDEAE3', color: 'auto' } : undefined,
    margins: { top: 70, bottom: 70, left: 100, right: 100 },
    children: [new Paragraph({ children: runs(text, { bold: !!opts.header }), spacing: { after: 0, line: 240 } })],
  });
}

function buildTable(rows) {
  const cols = rows[0].length;
  const width = Math.floor(CONTENT_WIDTH / cols);
  const widths = Array(cols).fill(width);
  widths[cols - 1] += CONTENT_WIDTH - width * cols;
  return new Table({
    width: { size: CONTENT_WIDTH, type: WidthType.DXA },
    columnWidths: widths,
    rows: rows.map((cells, r) => new TableRow({
      tableHeader: r === 0,
      children: cells.map((text, c) => cell(text, widths[c], { header: r === 0 })),
    })),
  });
}

function splitRow(line) {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
}

const markdown = fs.readFileSync(SRC, 'utf8').replace(/\r\n/g, '\n');
const start = markdown.indexOf('# ТЕКСТ ДОГОВОРА');
let body = start >= 0 ? markdown.slice(start + '# ТЕКСТ ДОГОВОРА'.length) : markdown;
const stop = body.indexOf('## На каких нормах построен');
if (stop >= 0) body = body.slice(0, stop);

const lines = body.split('\n');
const children = [];
let i = 0;
let firstHeading = true;

while (i < lines.length) {
  const trimmed = lines[i].trim();
  if (!trimmed) { i++; continue; }

  if (trimmed === '---') { children.push(rule()); i++; continue; }

  if (trimmed.startsWith('| ')) {
    const rows = [];
    while (i < lines.length && lines[i].trim().startsWith('|')) {
      const row = splitRow(lines[i]);
      if (!row.every((c) => /^:?-{3,}:?$/.test(c))) rows.push(row);
      i++;
    }
    if (rows.length) {
      const maxCols = Math.max(...rows.map((r) => r.length));
      const normalized = rows.map((r) => { const copy = r.slice(); while (copy.length < maxCols) copy.push(''); return copy; });
      children.push(buildTable(normalized));
      children.push(new Paragraph({ children: [new TextRun({ text: '', size: 12, font: FONT })], spacing: { after: 120 } }));
    }
    continue;
  }

  if (trimmed.startsWith('- ')) { children.push(bullet(trimmed.slice(2))); i++; continue; }

  if (trimmed.startsWith('### ')) {
    const text = trimmed.slice(4);
    // подзаголовок под названием договора — строка, а не раздел
    if (/^на выполнение/.test(text)) {
      children.push(new Paragraph({ children: runs(text), alignment: AlignmentType.CENTER, spacing: { after: 200 } }));
    } else {
      children.push(heading(text, 2));
    }
    firstHeading = false;
    i++;
    continue;
  }

  if (trimmed.startsWith('## ')) {
    const text = trimmed.slice(3);
    if (firstHeading && /^ДОГОВОР ПОДРЯДА/.test(text)) {
      children.push(new Paragraph({
        children: runs(text, { bold: true }),
        alignment: AlignmentType.CENTER,
        spacing: { before: 0, after: 120 },
      }));
    } else {
      children.push(heading(text, 1));
    }
    firstHeading = false;
    i++;
    continue;
  }

  if (trimmed.startsWith('# ')) { children.push(heading(trimmed.slice(2), 1)); i++; continue; }

  children.push(para(trimmed, { align: AlignmentType.JUSTIFIED }));
  i++;
}

const doc = new Document({
  numbering: {
    config: [{
      reference: 'bullets',
      levels: [{
        level: 0,
        format: 'bullet',
        text: '–',
        alignment: AlignmentType.LEFT,
        style: { paragraph: { indent: { left: 567, hanging: 284 } } },
      }],
    }],
  },
  styles: {
    default: {
      document: { run: { font: FONT, size: SIZE, color: '000000' } },
      heading1: {
        run: { font: FONT, size: 28, bold: true, color: '000000' },
        paragraph: { spacing: { before: 320, after: 160 }, keepNext: true },
      },
      heading2: {
        run: { font: FONT, size: 26, bold: true, color: '000000' },
        paragraph: { spacing: { before: 240, after: 140 }, keepNext: true },
      },
    },
  },
  sections: [{
    properties: { page: { margin: { top: 1134, right: 1134, bottom: 1134, left: 1134 } } },
    children,
  }],
});

Packer.toBuffer(doc).then((buffer) => {
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, buffer);
  console.log(`записано: ${OUT} (${buffer.length} байт)`);
});