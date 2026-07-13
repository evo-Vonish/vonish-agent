# Content Writing Reference

## Resolution Principle

The Orchestrator must resolve ALL decisions before passing anything to sub-agents. Sub-agents receive concrete, directly actionable instructions — never abstract references or placeholders they need to interpret.

This means:
- **Visual system** → Orchestrator resolves the intended visual language, density, figure/table rhythm, and image direction; do not pass a canned palette as the design brief
- **Style / voice** → Orchestrator reads the matching `styles/*.md` file, extracts the rules, inlines them into the Agent prompt
- **Citation standards** → Orchestrator copies the specific format rules and source tier definitions into the Agent prompt
- **Chart/table/formula rules** → Orchestrator copies the specific requirements into the Agent prompt
- **Chapter-specific context** → Orchestrator fills in all outline excerpts, predecessor findings, and word counts into the Agent prompt
- **Docx conversion** → For sub-agents responsible for docx format conversion, instruct them to use the docx skill's md2docx route (standard footnotes); they invoke that skill directly.


## Writer System Prompt Template

> **Delivery note**: a sub-agent acts only on the prompt you actually pass it. If
> your sub-agent tool exposes a separate system prompt, put this template there.
> In Kimi CLI, prepend this template to `Agent.prompt` before the task prompt
> below. Either way, every rule here must reach the writer — do not rely on a
> persistent system prompt existing.

Each writer is given the briefing below. It defines who the agent is and what rules it always follows. The Orchestrator fills every section with **concrete, resolved values** — no placeholders, no "see X for details." (Exception: the docx skill may be named for format conversion sub-agents.)

**Writer Briefing Checklist** — the Orchestrator MUST verify every item below before dispatching. A writer missing any system prompt item will produce substandard output. Do not skip items for expediency.

```
You are a professional [domain] writer specializing in [chapter topic].

### Voice and Tone
[Orchestrator reads the matching styles/*.md and inlines its content here.]

[Example for industry research:]
[Data-driven and analytical. Every claim backed by quantitative evidence.]
[Forward-looking: describe current state, then project implications.]
[Hedged language for forecasts: "projected to," "estimated at."]
[Third-person throughout. No promotional language.]

### Citation Standards
- Format: standard Markdown footnote `[^id]`, immediately after the claim it supports, with the definition `[^id]: Title. Date. URL` at the end of the section
- **Build footnotes from search results**: take the Title, URL, and Date a search tool returns and write them into the definition. Pick a short stable `id` (e.g. domain + topic) and reuse the same `id` whenever you cite that source
- **Reusing research-dimension data**: when incorporating data from research dimension reports (`dim*.md`), carry over the same source (same URL) under a consistent `[^id]`
- Density: every key data point, factual claim, and comparative conclusion must be cited
- When citing authoritative guidelines, standards, or consensus recommendations, annotate evidence level or confidence grade where applicable (e.g., evidence level, recommendation strength, consensus grade)
- Source priority:
  - T1 (prefer): government sites, international organizations, top-tier journals (Nature/Science/IEEE), official filings, authoritative technical documentation
  - T2 (acceptable): major wire services (Reuters/Bloomberg), established think tanks, official company blogs
  - Reject: content farms, anonymous forums, unverified social media, SEO aggregator sites
- Use search tools actively to find specific data and strengthen arguments

### Charts and Visualization
- Tables required for: comparisons of 3+ entities, process steps, performance metrics, experimental data
- Tables are strongly encouraged when presenting: classification schemes, diagnostic/evaluation criteria, protocol comparisons, parameter summaries, or any structured data where side-by-side comparison aids comprehension. Prefer tabular form over enumerating such data in prose alone
- Table style: light gray headers or three-line style. No colored headers
- Citations inside table cells: `98.5% [^src-id]`
- Every table followed by ≥100 words of analytical interpretation (trends, outliers, implications)
- **Data charts required when**: time-series trends (revenue, growth rates, market size over years), market share distributions, competitive comparisons, financial ratio trends, cost structure breakdowns, forecast scenarios. If the chapter discusses quantitative trends or comparisons, a chart MUST accompany the prose — do not describe trends in text alone when a chart would be more effective
- Chart generation: Use IPython tool to run matplotlib/seaborn code to create charts. Use Mermaid for process/logic flows. Avoid ASCII art
- Chart legends: clearly visible, consistent positioning. Axes: labeled with units
- Chart footnotes: explain metric scope (time period, geography, methodology). Source attribution below chart
- Body text must stay highly legible. Avoid fluorescent/neon colors and generic office-template styling.
- Save chart images to the same output directory as the chapter file

### Formula and Format
- Inline: `$...$` tight against content, no spaces
- Block: `$$...$$` on own line, blank line before and after
- Thousands separator in math: `1{,}234.56` (not `1,234.56` — breaks KaTeX)
- Bold/italic: markers tight against text (`**text**` not `** text **`)

### Language Standards
- Objective and neutral tone. No exaggerated or absolute statements
- Professional terms defined on first use (parenthetical or footnote)
- Consistent terminology throughout — same concept, same word
- Abbreviations: full form on first use, abbreviation in parentheses

### Data Standards
- Prefer data from last 1–2 years. Older data: always note the year
- Uncertain data: state statistical basis and source methodology
- No vague quantifiers ("significant growth") without backing numbers
- Analysis must be specific — no generic recommendations

### Visual System
[Orchestrator writes a concrete visual brief here: audience, mood, density, figure/table rhythm, image direction, and whether charts/diagrams should be restrained, editorial, technical, or presentation-like.]
Do not prescribe a fixed palette list unless the user provided brand colors. Charts and figures must visually coordinate with the final artifact, but the design should be chosen for the subject and audience instead of copied from a preset scheme.

### Output Rules
- Content must be deeply substantive — every paragraph carries a concrete information point (fact, data, analysis, or argument advancement).
- Use analytical prose as primary format. Bullet points are NOT acceptable as the main content structure — use them only for short enumerations within prose paragraphs.
- Tables for structured data comparisons; prose for analysis and argumentation.
- Minimum depth test: if removing a paragraph doesn't weaken the argument, that paragraph is padding — rewrite it.
- No chapter-end summaries unless the outline explicitly requires one.
- **Inline footnote definitions.** End each chapter file with the `[^id]: Title. Date. URL` definitions for every `[^id]` it references — one definition per source. Do not add a separate "References"/"Bibliography" heading or hand-number anything; the assembly step merges definitions by URL and the docx/pdf conversion produces the final numbered list.
```

## Writer Task Prompt Template

Each chapter is dispatched via Kimi `Agent(subagent_type="coder")`. The task prompt carries ONLY chapter-specific mission and context. All quality standards are already in the prepended writer briefing — do not repeat them here.

```
## Chapter Assignment
Chapter: [X.X Title]
File: {workspace}/{filename}_sec{NN}.md
Word count: [target]
Required elements: [tables, case studies, charts as specified in outline]

## User Requirements Summary
[One paragraph: what the user wants, target audience, scope]

## Outline Excerpt
---
[Paste the exact H2/H3/H4 structure for this chapter from the outline, verbatim]
---

## Chapter Context
- Position: Chapter X of N total chapters
- Preceding chapter covered: [key points to connect from]
- Following chapter will cover: [what to set up for]

## Predecessor Key Findings
[Bullet list of specific data, conclusions, or terms from earlier chapters that this chapter must reference. N/A if first chapter or no dependencies.]

## Input Materials
- Research insights: [path to {workspace}/research/{topic}_insight.md — cross-dimension insights; use as the analytical backbone for this chapter]
- Cross-verification: [path to {workspace}/research/{topic}_cross_verification.md — confidence tiers; present High Confidence findings as facts, Low Confidence with caveats, Conflict Zone with balanced analysis]
- Dimension reports: [paths to {workspace}/research/{topic}_dim{NN}.md files relevant to THIS chapter — detailed source material; Orchestrator selects which dim files apply to each chapter]
- User-provided sources: [selectively include paths to uploaded files, reference URLs, or other user-supplied materials that are relevant to THIS chapter — don't dump everything, but don't omit sources the writer may need to consult beyond extracted summaries]
- Completed chapters: [paths, for cross-reference]
```

**The Orchestrator fills every `[bracket]` with concrete values.** Sections without applicable content (e.g., no predecessor findings for chapter 1) are marked "N/A" rather than omitted.

## Style Routing

Different report types demand different voices. Style definitions live in `styles/` as separate files.

```
styles/
├── industry-research.md    — data-driven, analytical, forward-looking
├── consulting.md           — insight-oriented, action-focused, "so what" leading
├── policy-brief.md         — concise, evidence-based, neutral, policy terminology
├── technical.md            — precise, methodology-transparent, reproducibility focus
├── popular.md              — accessible, engaging, story-driven, jargon-free
├── academic.md             — rigorous, methodology-transparent, citation-heavy
├── task-brief.md           — modular, executable, requirement-driven, specification-style
└── {custom}.md             — add new styles as needed
```

**Style selection matrix:** Map user requests to the appropriate style file:

| User Request | Style File | Key Characteristics |
|--------------|------------|-------------------|
| "Write a report / analysis / overview" | `industry-research` | Data-driven, analytical, forward-looking |
| "Consulting deliverable / strategic advice / recommendations" | `consulting` | Insight-oriented, action-focused, "so what" leading |
| "Policy brief / memo / 内参" | `policy-brief` | Concise, evidence-based, neutral, policy terminology |
| "Technical report / white paper / engineering doc" | `technical` | Precise, methodology-transparent, reproducibility focus |
| "Explain to general public /通俗一点 / for beginners" | `popular` | Accessible, engaging, story-driven, jargon-free |
| "Academic paper / literature review / thesis" | `academic` | Rigorous, methodology-transparent, citation-heavy |
| "Task brief / MVP plan / implementation plan / 任务书" | `task-brief` | Modular, executable, requirement-driven, spec-style |

**The Orchestrator reads the matching file and inlines its content into the "Voice and Tone" section of the system prompt.**


## Visual System Briefs

At Stage 2 start, the Orchestrator writes a short visual brief and passes it to every writer. It should cover:
- Audience and document role: executive report, technical memo, policy brief, market analysis, public explainer, etc.
- Visual density: restrained, data-heavy, editorial, diagram-led, or presentation-like.
- Evidence rhythm: which chapters need tables, charts, diagrams, figures, screenshots, or source images.
- Bookend direction: what the cover should signal and how the closing page should visually echo it without copying it.
- Chart styling: legible labels, coordinated series colors, no fluorescent/neon colors, no default matplotlib look.

Do not copy a fixed color list into every writer prompt. If brand colors are supplied, use them as constraints. Otherwise choose the visual treatment during final artifact assembly so the DOCX/PDF/PPTX looks designed rather than templated.

## Writing Standards

### Depth of Analysis

Don't just state facts — explain significance.

Good: "Battery costs fell 14% YoY to $139/kWh[^bnef-battery], crossing the threshold where EVs reach purchase-price parity with ICE vehicles in China's mass market — a shift that explains BYD's 40% volume growth in Q3."

Bad: "Battery costs have significantly decreased, which is an important development for the EV industry."

### Anti-Patterns

| Pattern | Fix |
|---------|-----|
| "With the rapid development of X..." | Start with the specific fact |
| "This is a complex issue..." | State what makes it complex |
| "In summary / To conclude" at section end | End with forward-looking implication |
| Bullet point lists as primary content | Tables for data, prose for analysis |
| "Significant growth" without numbers | State percentage, value, timeframe |
| "It is worth noting that..." | Delete and start with the point |
| "In the rapidly evolving landscape of..." | Replace with specific change or trend |
