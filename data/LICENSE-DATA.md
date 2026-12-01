# Data license and attribution

## Olist Brazilian E-Commerce Public Dataset

- Source: https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce
- Publisher: Olist
- License: Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)
- License text: https://creativecommons.org/licenses/by-nc-sa/4.0/

The dataset is real, anonymized commercial data from a Brazilian marketplace. Conditions that apply to this repository:

1. Attribution is required. Credit Olist as the source of the data.
2. Use is non-commercial. This project must not be used for commercial purposes.
3. Share-alike applies. Derived data files (for example the sample in `data/sample/`) are shared under the same license.
4. The full raw files are not stored in this repository. Only a small stratified sample is committed. Download the full dataset with `make data-download`.

Code in this repository is licensed separately under the MIT license (see `LICENSE`). The data license applies to the dataset and to files derived from it.

## IBGE territorial meshes

- Source: Instituto Brasileiro de Geografia e Estatistica (IBGE), Malhas API, https://servicodados.ibge.gov.br/api/docs/malhas
- Used for: state boundaries in `data/reference/br_states.geojson`
- Attribution to IBGE is required.

## Public holidays

Holiday annotations use the `holidays` Python package (MIT license). Black Friday is computed as a rule: the Friday after the fourth Thursday of November.
