# gaxis recipe catalog

## Analysis recipes (table -> table)

| id | title | input | outputs | params | note |
|---|---|---|---|---|---|
| amr-cooccurrence | AMR gene co-occurrence network | long table: sample,gene[,gene_class] | ['nodes.csv', 'edges.csv'] | ['min_prevalence', 'min_support', 'weight'] | consumes gene calls from bacmap/ABRicate; does not run AMR calling |
| newick-to-table | Newick tree -> edge table (optional tip metadata) | .nwk/.newick/.tree Newick file, optional metadata table | ['tree_edges.csv'] | ['metadata'] | layout/format conversion only; the tree itself comes from IQ-TREE or bacmap |
| mantel | Mantel test (distance matrices) | long table: sample_a,sample_b,matrix,distance (exactly two matrices) | ['mantel_points.csv'] | ['permutations'] | thin standard method; matrix construction and labels come from upstream |
| pcoa | PCoA from a distance matrix | long table: sample_a,sample_b,distance | ['pcoa_coordinates.csv'] | ['dimensions'] | classical MDS; distances are supplied upstream |
| differential-abundance | Two-group differential abundance | long table: sample,group,feature,abundance | ['differential.csv'] | ['group_a', 'group_b', 'permutations'] | difference of means with label permutation; no distributional assumption |

## Figure recipes (table -> figure)

| id | title | kind | required | optional | analysis |
|---|---|---|---|---|---|
| amr-network | AMR co-occurrence network | figure | source, target, weight | source_class, target_class, support, jaccard | amr-cooccurrence |
| amr-prevalence-bar | AMR gene prevalence | figure | gene, prevalence | gene_class, samples | amr-cooccurrence |
| snp-tree | SNP tree with tip annotation | figure | parent, child, branch_length | amr_class, source, is_tip |  |
| amr-summary | AMR network + prevalence summary | composite |  |  | amr-cooccurrence |
| amr-tree-summary | AMR network + SNP tree + prevalence | composite |  |  | amr-cooccurrence |
| amr-class-prevalence | AMR class prevalence | figure | gene_class, prevalence | gene, samples |  |
| mantel-scatter | Mantel distance scatter | figure | distance_a, distance_b | sample_a, sample_b |  |
| pcoa-scatter | PCoA ordination | figure | axis1, axis2 | sample, explained_1, explained_2 |  |
| differential-bar | Differential abundance | figure | feature, difference, significant | mean_a, mean_b, p_value, p_adjusted, neg_log10_p |  |
| pcoa-grouped-scatter | PCoA ordination with groups | figure | axis1, axis2, group | sample, explained_1, explained_2 |  |
| snp-tree-plain | SNP tree (no tip metadata) | figure | parent, child, branch_length | is_tip |  |
| amr-sample-tree-summary | AMR summary + sample tree | composite |  |  | amr-cooccurrence |
| snp-tree-metadata | SNP tree with species colour | figure | parent, child, branch_length, species | is_tip, serotype, st |  |
| amr-tree-metadata-summary | AMR summary + species-coloured sample tree | composite |  |  | amr-cooccurrence |
| differential-volcano | Differential abundance volcano | figure | difference, neg_log10_p, significant | feature, p_value, p_adjusted |  |
| snp-tree-source | SNP tree coloured by source | figure | parent, child, branch_length, source | is_tip, species, serotype, st |  |
| amr-tree-source-summary | AMR summary with source-coloured tree | composite | sample, gene | gene_class | amr-cooccurrence |
| snp-tree-st | SNP tree coloured by sequence type | figure | parent, child, branch_length, st | is_tip, species, serotype, source |  |
| amr-tree-st-summary | AMR summary with ST-coloured tree | composite | sample, gene | gene_class | amr-cooccurrence |

## Workflow recipes (Snakemake)

| id | input | outputs | tools |
|---|---|---|---|
| snp-tree | ['alignment.fasta', 'metadata.csv (optional)'] | ['results/tree.nwk', 'results/iqtree.log'] | ['iqtree2'] |
