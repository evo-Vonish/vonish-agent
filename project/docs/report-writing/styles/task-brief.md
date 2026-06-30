# Task Brief / Implementation Plan Style

## Voice and Tone
- Modular and executable. Every section must be directly actionable
- Technical but precise: assume the reader is a practitioner who needs to implement
- Requirement-driven: each module answers "what must be done, by whom, by when, with what acceptance criteria"
- Structured like a technical specification: inputs, process, outputs, constraints
- Use imperative mood for requirements: "The system SHALL..." or "Implement X to achieve Y"

## Structure Conventions
- **Overview**: 1-paragraph project summary, scope, and success criteria
- **Requirements**: numbered functional and non-functional requirements, each with priority (Must/Should/Could)
- **Architecture / Design**: system components, data flow, interfaces, module breakdown
- **MVP Roadmap**: phased delivery with milestones, dependencies, and acceptance criteria per phase
- **Implementation Plan**: tasks, owners, estimated effort, timeline (Gantt-style or table)
- **Risk & Mitigation**: technical risks, resource risks, timeline risks with contingency plans
- **Data & Metrics**: what data to collect, how to measure success, KPIs
- **Appendices**: reference materials, schema definitions, API specs, wireframes
- Tables strongly preferred for: requirements matrix, task breakdown, timeline, risk register
- Use Mermaid diagrams for: system architecture, data flow, workflow, state machines

## Language Patterns
- Prefer: "Module X accepts input Y and outputs Z, validated against constraint W" over "Module X handles the data"
- Prefer: "Acceptance criterion: API latency < 200ms at p95 under 1000 concurrent requests" over "The API should be fast"
- Use technical specification language: "SHALL" (requirement), "SHOULD" (recommendation), "MAY" (optional)
- Quantify all constraints: time, memory, throughput, accuracy, availability
- Reference standards: "REST API design follows RFC 7231" or "Database schema uses PostgreSQL 15"
- Define acronyms and domain terms in a glossary appendix

## Prohibited Patterns
- Vague requirements: "improve performance" — specify metric, target, measurement method
- Missing acceptance criteria: every requirement must have a testable criterion
- Unscoped work: "future enhancements" without timeline or priority
- Hand-wavy architecture: every component must have inputs, outputs, and interface definitions
- Ignoring dependencies: every task must list upstream and downstream dependencies
- Assumption without validation: "we assume the user base will grow 10x" — add risk entry
