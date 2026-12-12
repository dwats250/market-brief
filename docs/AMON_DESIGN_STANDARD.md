# Amon Hen publication design standard

This is the implementation contract for publication chrome and editorial composition. It carries forward AH-BRIEF-04 (`08c411a`), AH-EDITORIAL-GRAMMAR-01 (`e2f6398`), the typography and geometry in [AMON_DESIGN_SYSTEM.md](AMON_DESIGN_SYSTEM.md), and Dotty’s About and art direction (`446ab9d9`). Its authorized successor is the canonical standard below
(MI-BRIEF-COMPOSITION-02-R1): the refined Brief's type, spacing, rules and conventions, made publication-wide. Where
arrangements changed here, use this document. The current entrance card and inline Brief disclosure summaries supersede their older phone-edge and stacked arrangements.

| Component | Canonical implementation |
| --- | --- |
| Palette and type | `templates/amon-foundation.css` owns paper, surface, ink, muted, faint, teal, frost, line, rule and semantic colors. The Brief owns its existing light overrides. Use the sans for reading text and controls, the serif heading hierarchy for every page's headings (the Second Read included), the caps label for labels, monospace for key figures only, and tabular numerals in values and tables. Reading text and deck sizes come from the foundation's `--body`, `--body-lh` and `--deck`. Preserve semantic signs and units alongside color. |
| Measure and rhythm | The maximum frame is 1000 px, with 54 px gutters and a 36 px top inset. At 600 px and below, use 16 px gutters and a 14 px top inset. The main reading measure is 700 px. Use the foundation’s 4, 8, 12, 16, 24, 32 and 48 px scale; on a phone its larger steps are 18, 24 and 32 px. A section boundary is `--section-gap` above its rule and `--section-pad` below (48 + 16 px; 24 + 12 px on a phone). Keep headings, prose and related borders aligned on the reading edge. Accepted inset figures and dense tables keep their purpose-built widths. |
| Masthead | Include `_amon_masthead.html.j2`. Keep the 4 px teal lead rule, four ordered destinations, active-route state, skip link and visible keyboard focus. The special edition uses this masthead and the native reading frame. |
| Rules and entrance | Use a single 1 px line for meaningful section boundaries and quieter rules within a section. The Second Read entrance has a complete rounded outline at all widths. It uses one separator between issues, with clear space below its label and above the first issue. Existing issue articles retain their approved card and figure geometry. |
| Disclosures | Use native `details` and `summary`, titled in ink (sans 650 15 px) with a faint marker. The shared `disclosure` macro provides the title and muted detail in the same text flow, with a natural wrap and one marker. The Brief guide remains directly addressable at `#how-to-read`. Adjacent disclosures form one group, with no extra separator at the guide-to-sources seam. Keep meaningful section and nested evidence boundaries. |
| Sources | Put citation clusters on a dedicated line beneath their prose or figure caption. Use the shared `source_line` macro for inline source clusters and the existing paragraph treatment for standalone source blocks. Keep Brief evidence marks beside claims and retain attribution whose legal wording includes an inline link. A source link to an externally published PDF is a citation. Edition PDF downloads and PDF files stay out of reader trees. |
| Footer | Use the shared `footer` macro and `_amon_publication.css`. Place the single footer after the main reading landmark. It carries publication identity, About, Sources & methodology and attribution. The Brief adds its existing methodology and theme control to this region. No repeated primary navigation, artwork or sticky treatment. |

## Editorial exceptions and custody

- The original Ridge art remains scoped to the About introduction, including the owner-approved phone background with scrim. Analytical pages remain free of decorative art.
- The accepted Issue 000 and Issue 001 diagrams, card, measure, labelled blocks, key-value tiles and rights notices retain their existing edition-specific presentation. Their typography is the publication's (owner-directed, MI-BRIEF-COMPOSITION-02-R1), set by the shared chrome layer over the unchanged article stylesheet. Shared publication chrome sits around the articles.
- The native special keeps R1’s section order, paired values, chart geometry, comparisons, callouts, figures, source URLs, rights credit and December 9 cutoff. Its article body uses the canonical heading and reading treatment. Values use tabular numerals. The rate range stays on one line without negative tracking. The frozen original HTML and PDF are private inputs, outside the served tree.
- The recorded Brief preserves its edition date and evidence clocks. The December 10 edition and automation decisions remain separate.

## Integration

Native templates include `_amon_publication.css` inline under their existing constraints and call `_amon_publication.html.j2` for shared markup. The default legacy Brief path keeps its established template behavior. The native owner replay calls `amon_special.render_special` with the hash-verified private editorial HTML. Use a fresh output root per assembly and bind the served bytes to a complete manifest. Existing rights and owner-preview gates still apply.

The owner assembly adapter consumes an exact, manifest-verified predecessor to carry forward accepted editorial assets and the Fortify fixes. It uses the same CSS, shared macros and special renderer as normal source replay. Subsequent merges should use the source templates for renderer changes and the predecessor manifest for any separately approved editorial integration. The build adds no browser libraries, external stylesheets, remote fonts or runtime services.

## Canonical successor (MI-BRIEF-COMPOSITION-02-R1)

Owner-authorized on December 10, 2026: the refined Brief is the preferred visual expression of Amon Hen, and its type,
weights, heading hierarchy, secondary text, responsive spacing, rules and graphical conventions are the standard for
The Second Read, Research, the Reference Library and About. Each surface keeps its editorial purpose, reading measure,
content and artwork; no article is redesigned or rewritten.

The standard lives in shared tokens and stylesheets, never in page-specific overrides:

| File | Owns |
| --- | --- |
| `templates/amon-foundation.css` | Tokens, including the phone spacing scale and the type and section roles (`--body`, `--body-lh`, `--deck`, `--section-gap`, `--section-pad`) |
| `templates/amon.css` | Native pages (Research, Reference Library, About, special, editions archive): reading text, deck and section heads on the role tokens; ink disclosure titles |
| `templates/_amon_sr_chrome.css` | The Second Read: the publication's faces and section rhythm over the unchanged article stylesheet |
| `templates/_amon_brief_composition.css` | The Brief's own fixed gaps mapped onto the scale |

**Dual-viewport acceptance.** One semantic hierarchy, two responsive expressions. A change is accepted only after
representative pages of every surface are compared side by side at a genuine phone width (390 CSS px) and a desktop
width (1140 CSS px), in each theme the page offers. Composition, reading order, balance, hierarchy and disclosure are
judged, not only overflow. Neither viewport regresses in service of the other.

**Pin.** The accepted AH-DESIGN-STANDARD-01 assembly (assembly digest `798e7816…db76`) is reconciled onto these
stylesheets by a substitution-only adapter: every served page differs from its accepted bytes only in its shared
stylesheets, which is proved page by page by reversing the substitution. Successor assembly digest: `4671006f133bfede2b78ffa76be392562a74ff9f341734ec090c7c97a66d7c64`
(79 files, 57 pages restyled). Canonical stylesheet SHA-256:

- `amon-foundation.css`: `9e045bea09748e1355b9271c25188bdc30101d0e595c03d368096e2c8052a87d` (was `aef0e3d9fc12…`)
- `amon.css`: `245c8b2a464e7c933f1af157125dc80aa6fd3cd79076da380c602de26ff35875` (was `c2ddd2b71abd…`)
- `_amon_sr_chrome.css`: `023e957abd56f4607f5841b2ec730d9e3086cad1aa0f4df724d77dafdf1d44ae` (was `c9323ab4ca38…`)

SHA-256 of each stylesheet as inlined (the file without its final newline).

The Brief's light palette remains the Brief's. Research, the Reference Library, About and The Second Read stay dark,
with their dark-drawn charts and art; a publication-wide light theme would be new functionality, outside this pass.
