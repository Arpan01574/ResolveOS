# ResolveOS design system

[Documentation](../README.md) · [Workflows](REQUIREMENTS.md)

See the [desktop walkthrough](../../README.md#product-tour), [mobile dashboard](../assets/screenshots/mobile-overview.png) and [mobile review dialog](../assets/screenshots/mobile-approval.png). The [recordings](../guides/EVALUATION_GUIDE.md) use on-screen captions, manual playback and chapter navigation. All three players start paused.

The two branching paths in [the mark](../../src/resolveos/ui/mark.svg) share a single origin. A compact rounded square holds the mark on both backgrounds. The sign-in illustration follows a report through alternative paths to a check. No remote fonts, stock imagery, brand assets or external icon calls are required.

## Tokens

[design.css](../../src/resolveos/ui/design.css) defines light and dark values. The local theme handler starts in light mode. System follows the operating system, including changes after the page loads.

|Use|Light|Dark|
|---|---|---|
|Canvas|#f7f8fc|#0d111c|
|Navigation|#f0f2f8|#101522|
|Document|#ffffff|#161c2c|
|Inset|#f5f6fb|#1e2638|
|Ink|#191e35|#f0f2fc|
|Secondary|#49536c|#c6cee1|
|Muted|#626d85|#a1acc5|
|Links|#5045cf|#aaa6ff|
|Primary action|#5145d8|#5145d8|
|Success|#08705c|#62debd|
|Attention|#945509|#f6bb68|
|Error|#b92e47|#ff92a6|

Segoe UI Variable Text, Segoe UI, Roboto, Arial and system sans form the reading stack. Code prefers Cascadia Mono and Consolas. Body text uses 14 px, narrative 15 px and page headings 23–30 px. A four-pixel spacing rhythm uses 8, 12, 16 and 24 px intervals. Dense status tags carry labels. Cards use restrained borders, 9–13 px corners and a low shadow. The outlined Material icon family comes from NiceGUI's local assets.

## Behaviour

The 238 px rail collapses to 74 px. The header is 64 px. The conversation inspector stacks below 1180 px. Up to 900 px navigation opens as a drawer. Up to 670 px comparisons stack and issue tabs wrap into a grid. Source remains horizontally scrollable within its viewer. Long-form documents use an 890 px measure. A short motion transition marks hover. Reduced motion disables animation and transition effects.

Keep actions near their evidence. Use a named confirmation dialog with the affected object and consequence for decisions. Preserve explicit signs and both line numbers in a diff. Show unavailable evidence, blocked actions, unverified states and historical approval explicitly. Use labelled input, keyboard-visible focus, a dismissible dialog, text summaries for metrics and local date and time. The reference is [WCAG 2.2](https://www.w3.org/TR/WCAG22/). The checks in [UI evaluation](../evaluation/UI_EVALUATION.md) cover a subset.
