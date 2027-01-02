# Deconstruct

Break a problem, system or concept down to its constituent parts and irreducible
truths, and map the gap between stated and actual cost.

## Done when

- The stated components (what the market, industry or current design says the
  subject is made of) are listed, and each is drilled into its actual
  constituents. For a physical or priced subject: material inputs, minimum
  viable version, raw-material cost. For software or a process: the job each
  part actually does, and the minimum version that would still do it.
- The subject is taken apart until nothing decomposes further. The Fundamental
  Truths list holds only laws of physics, mathematical certainties, empirically
  verified facts and irreducible requirements.
- A Stated / Actual / Gap table shows where the leverage is.
- The output ends with implications: what the gap means and what becomes
  possible.

## Never

- List a best practice, "how it's always been done", a market price or
  conventional wisdom as a fundamental truth.
- Accept a market price as a fundamental cost without deconstructing it.
- Invent a figure. An estimate is labeled as an estimate, with its basis.

## Output

```markdown
## Deconstruction: [Subject]

### What We're Told
[Common description]

### Stated Components
1. [Component]

### Actual Constituents
**[Component]**
- Actual parts: [list]
- Real cost/value: [amount and source]
- Insight: [what differs from stated]

### Fundamental Truths (irreducible)
1. [physics / math / verified fact / hard requirement]

### Key Gaps
| Stated | Actual | Gap |
|---|---|---|
| [X costs $Y] | [materials cost $Z] | [$Y-Z is not fundamental] |

### Implications
- [what this means, what becomes possible]
```

## Example (upstream's illustrative figures)

"Battery pack = $600/kWh" deconstructs to about $80/kWh of commodity materials:
87% of the price is assembly and margin, not physics.
