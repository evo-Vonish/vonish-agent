# DOCX Format Reference

## Required Document Structure

A professional DOCX report must include these structural elements, in this order:

### 1. Cover Page
- Report title (centered, large font)
- Subtitle or description (optional, centered)
- Date of completion
- Author / organization (if applicable)
- Version number (if applicable)

### 2. Table of Contents
- Auto-generated, with page numbers
- Includes all H1, H2, H3 levels
- Update before final delivery

### 3. Executive Summary (if formal report)
- 1 page maximum
- Standalone: busy reader gets the core message without reading the body
- 3–5 most important findings prominently featured
- No citations in summary (sources are in body)

### 4. Body Content
- Follows the outline hierarchy exactly
- H1 = Report title (no number)
- H2 = Chapters (numbered: 1., 2., 3.)
- H3 = Sections (numbered: 1.1, 1.2)
- H4 = Subsections (numbered: 1.1.1, 1.1.2)
- H5 is forbidden — flatten or merge into H4

### 5. Conclusion / Recommendations
- Synthesizes across chapters, not summarizes each sequentially
- Recommendations are actionable and specific
- Addresses limitations honestly

### 6. References / Bibliography
- Numbered or author-date format
- Follows GB/T 7714 (Chinese) or APA (English) as specified
- Includes URL for web sources, DOI for journal articles

### 7. Appendices (if needed)
- Supplementary data, detailed tables, code listings, methodology notes

## Typography & Layout Standards

### Chinese Documents
| Element | Font | Size | Weight | Color |
|---------|------|------|--------|-------|
| Body text | 宋体 (SimSun) or 思源黑体 (Noto Sans SC) | 小四 (12pt) | Regular | Black |
| H1 (Title) | 黑体 (SimHei) | 小二 (18pt) | Bold | Black |
| H2 (Chapter) | 黑体 (SimHei) | 小三 (15pt) | Bold | Black |
| H3 (Section) | 黑体 (SimHei) | 四号 (14pt) | Bold | Black |
| H4 (Subsection) | 黑体 (SimHei) | 小四 (12pt) | Bold | Black |
| Table header | 黑体 (SimHei) | 小四 (12pt) | Bold | Black |
| Table body | 宋体 (SimSun) | 小四 (12pt) | Regular | Black |
| Footnote | 宋体 (SimSun) | 小五 (9pt) | Regular | Gray (#666666) |
| Page number | 宋体 (SimSun) | 小五 (9pt) | Regular | Black |

### English Documents
| Element | Font | Size | Weight | Color |
|---------|------|------|--------|-------|
| Body text | Times New Roman or Arial | 12pt | Regular | Black |
| H1 (Title) | Arial | 18pt | Bold | Black |
| H2 (Chapter) | Arial | 15pt | Bold | Black |
| H3 (Section) | Arial | 14pt | Bold | Black |
| H4 (Subsection) | Arial | 12pt | Bold | Black |
| Table header | Arial | 12pt | Bold | Black |
| Table body | Times New Roman | 12pt | Regular | Black |
| Footnote | Times New Roman | 9pt | Regular | Gray (#666666) |
| Page number | Times New Roman | 9pt | Regular | Black |

### Page Layout
- Paper size: A4 (210mm × 297mm)
- Margins: Top 2.54cm, Bottom 2.54cm, Left 3.17cm, Right 3.17cm
- Line spacing: 1.5 lines or fixed 20pt
- Paragraph spacing: 6pt before, 6pt after
- Page numbers: Bottom center, starting from Table of Contents (or body if no TOC)
- Header: Report title (optional, right-aligned, small font)
- Footer: Page number (centered)

### Tables
- Use "three-line table" style: top border, header-bottom border, bottom border
- No vertical borders
- Header row: light gray background or bold text
- Numbered: "Table 1: Title" above the table
- Source note below: "Source: [citation]"
- Every table followed by ≥100 words of analytical interpretation in the prose

### Figures & Charts
- Numbered: "Figure 1: Title" below the figure
- Source attribution below the figure
- Minimum 300 DPI for images
- Charts use the assigned color scheme from `content.md`

### Footnotes
- Superscript numbers in body text
- Footnote definitions at bottom of page or end of section
- Format: `[^id]: Title. Date. URL` (will be renumbered by md2docx)
- Never use footnotes in Executive Summary

## Style-Specific Adjustments

### Popular / General Audience
- Larger body font (13pt or 14pt) for readability
- More generous line spacing (1.75 lines)
- Wider margins for "air"
- Use callout boxes for key facts
- Include infographics or illustrations where possible

### Academic
- Strict adherence to citation style (GB/T 7714 or APA)
- Double-spaced or 1.5-spaced as required by journal
- Include page numbers in table of contents
- Abstract on separate page before body
- Keywords below abstract

### Task Brief / Implementation Plan
- Compact layout: 1.15 line spacing, smaller margins (2cm all sides)
- Use task tables with Gantt-style timeline
- Code blocks in monospace font (Courier New or Consolas)
- Mermaid diagrams rendered as vector images
- Color-code priority levels: red (Must), yellow (Should), green (Could)

### Consulting
- Pyramid principle layout: key message first, then supporting points
- Use callout boxes for recommendations
- Action-oriented tables: "Recommendation | Owner | Timeline | Impact"
- Professional but approachable design

## Quality Gate for DOCX Output

Before delivering, verify:
- [ ] Cover page present with title and date
- [ ] Table of Contents generated and page numbers correct
- [ ] All heading levels numbered sequentially (H2, H3, H4)
- [ ] No H5 or deeper nesting
- [ ] Page numbers appear on all pages (except cover)
- [ ] Font consistency: one body font, one heading font throughout
- [ ] Line spacing uniform across body text
- [ ] Tables are three-line style with numbered captions
- [ ] Figures have numbered captions and source notes
- [ ] Footnotes are properly formatted and linked
- [ ] References follow specified format (GB/T 7714 or APA)
- [ ] No widows/orphans at page breaks (where possible)
- [ ] Document passes spell-check
