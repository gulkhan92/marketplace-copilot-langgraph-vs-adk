# Image attribution

Every image on the site is authored in this repository. There are no third-party photographs, no
stock images and no pictures of people.

| Files | Source | Licence |
|---|---|---|
| `*.svg` (hero dashboard, six solution illustrations, secure infrastructure, team board, skyline, four article covers) | `apps/web/scripts/build-illustrations.mjs` | Same licence as the repository |
| `og-default.png` | Rendered from SVG by the same script | Same licence as the repository |

The illustrations are schematic and carry no data values. The skyline is stylized and does not
depict a real city.

## Photographs from the plan

The plan lists seven photographs (analytics workspace, warehouse, Sao Paulo skyline, customer
support, online seller packaging, team planning, server room). They were not downloaded or
converted here: no photographs were obtained, and the pages use the SVG illustrations above
instead, which the plan allows for diagrams and illustrations. To add a photograph, list it in
`scripts/images.json` with its source URL, author and licence, place the original in
`apps/web/scripts/originals/`, run `npm run images`, and add a row to this table.
