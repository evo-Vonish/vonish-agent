# DOCX Format Reference

## Required Document Structure

A professional DOCX report must include these structural elements, in this order:

### 1. Cover Page
- Report title (centered, large font)
- Subtitle or description (optional, centered)
- Date of completion
- Author / organization (if applicable)
- Version number (if applicable)
- Uses a deliberate theme and non-default font stack unless the user requests a plain/default document
- Visually coordinates with the closing page without copying it exactly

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
- Must function as the document's closing page for polished deliverables. It may be titled "Conclusion", "Recommendations", "Closing Summary", "Next Steps", or the user's preferred equivalent.

### 6. References / Bibliography
- Numbered or author-date format
- Follows GB/T 7714 (Chinese) or APA (English) as specified
- Includes URL for web sources, DOI for journal articles

### 7. Appendices (if needed)
- Supplementary data, detailed tables, code listings, methodology notes

## Typography & Layout Standards

Use the DOCX Artifact Engine's theme system for actual fonts, spacing, heading hierarchy, and table treatment. Do not hardcode default Word fonts or a fixed palette unless the user explicitly asks for a plain/default document or supplies brand guidelines.

### Typography Principles
- Heading and body typography must feel intentionally paired, not like untouched Word defaults.
- Chinese and Latin text should each receive appropriate font roles from the engine; do not mix random font families by hand.
- Use a clear H1-H4 hierarchy. H5 is forbidden — flatten or merge into H4.
- Captions, source notes, and footnotes should be visually quieter than body text but remain legible.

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
- Charts should coordinate with the artifact's visual system and avoid the default matplotlib look.
- Use figures/charts/diagrams when they clarify the argument. Do not deliver a data-heavy report as prose only unless the user explicitly requests text-only.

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
- Code blocks use the engine's monospace role and should be visually distinct from prose.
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
- [ ] Closing / recommendations / closing-summary page present
- [ ] Table of Contents generated and page numbers correct
- [ ] All heading levels numbered sequentially (H2, H3, H4)
- [ ] No H5 or deeper nesting
- [ ] Page numbers appear on all pages (except cover)
- [ ] Font consistency: one body font, one heading font throughout
- [ ] No default-looking Word typography/theme unless explicitly requested
- [ ] Line spacing uniform across body text
- [ ] Tables are three-line style with numbered captions
- [ ] Figures have numbered captions and source notes
- [ ] Data-heavy or visual topics include at least one table, chart, diagram, or figure where useful
- [ ] Footnotes are properly formatted and linked
- [ ] References follow specified format (GB/T 7714 or APA)
- [ ] No widows/orphans at page breaks (where possible)
- [ ] Document passes spell-check
