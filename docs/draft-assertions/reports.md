# The reports behind the drafted assertions

Each report as the models were given it: the title it was filed under and its text before any assertion was
added. Read it beside the rows for the same issue in [`review.csv`](./review.csv), where the verdicts go. The
[README](./README.md) says how.

This page is written by `review_drafts build` (`src/babel_validation/tools/review_drafts.py`), so edits to it
are lost.

## Babel#70

Filed 2022-09-23: <https://github.com/NCATSTranslator/Babel/issues/70>

```text
UMLS IDs where labels still aren't retrieved

These seem to be pharmacological substances (although some are other types as well)
[Prophylactic substance](https://uts.nlm.nih.gov/uts/umls/concept/C1268823) C1268823
[Basal insulin](https://uts.nlm.nih.gov/uts/umls/concept/C0650607) C0650607
[Recombinant human insulin analog-containing product](https://uts.nlm.nih.gov/uts/umls/concept/C1277075) C1277075

Looks like something different is happening with some of these: https://nodenormalization-sri.renci.org/1.3/get_normalized_nodes?curie=UMLS%3AC1268823&curie=UMLS%3AC0650607&curie=UMLS%3AC1277075&conflate=true

For two, the IDs are also the labels (rather than the actual human-readable labels).  Only 1 actually has "null"
```

Statements to judge:

```text
DoesNotResolve|UMLS:C0650607|conflations=DrugChemical+GeneProtein
    UMLS:C0650607 = (in a clique called UMLS:C0650607)
DoesNotResolve|UMLS:C1268823|conflations=DrugChemical+GeneProtein
    UMLS:C1268823 = (not found)
DoesNotResolve|UMLS:C1277075|conflations=DrugChemical+GeneProtein
    UMLS:C1277075 = (in a clique called UMLS:C1277075)
HasLabel|UMLS:C0021641|Insulin|conflations=none
    UMLS:C0021641 = Insulin
HasLabel|UMLS:C0650607|Basal insulin|conflations=none
    UMLS:C0650607 = (in a clique called UMLS:C0650607)
HasLabel|UMLS:C1268823|Prophylactic substance|conflations=none
    UMLS:C1268823 = (not found)
HasLabel|UMLS:C1277075|Recombinant human insulin analog-containing product|conflations=none
    UMLS:C1277075 = (in a clique called UMLS:C1277075)
Resolves|UMLS:C0021641|conflations=DrugChemical+GeneProtein
    UMLS:C0021641 = Insulin
Resolves|UMLS:C0650607|conflations=DrugChemical+GeneProtein
    UMLS:C0650607 = (in a clique called UMLS:C0650607)
Resolves|UMLS:C1268823|conflations=DrugChemical+GeneProtein
    UMLS:C1268823 = (not found)
Resolves|UMLS:C1277075|conflations=DrugChemical+GeneProtein
    UMLS:C1277075 = (in a clique called UMLS:C1277075)
```

## Babel#71

Filed 2022-09-23: <https://github.com/NCATSTranslator/Babel/issues/71>

```text
MONDO IDs where labels and equivalent IDs aren't being retrieved (null)

* [MONDO:0008345](https://monarchinitiative.org/disease/MONDO:0008345) idiopathic pulmonary fibrosis
* [MONDO:0004955](https://monarchinitiative.org/disease/MONDO:0004955) metabolic syndrome 
* [MONDO:0021668](https://monarchinitiative.org/disease/MONDO:0021668) disorder involving pain
* [MONDO:0005569](https://monarchinitiative.org/disease/MONDO:0005569) cartilage disease
* [MESH:D000375](https://meshb.nlm.nih.gov/record/ui?ui=D000375) Aging
```

Statements to judge:

```text
HasLabel|MESH:D000375|Aging|conflations=DrugChemical+GeneProtein
    MESH:D000375 = (not found)
HasLabel|MONDO:0004955|metabolic syndrome|conflations=DrugChemical+GeneProtein
    MONDO:0004955 = (not found)
HasLabel|MONDO:0005569|cartilage disease|conflations=DrugChemical+GeneProtein
    MONDO:0005569 = (not found)
HasLabel|MONDO:0008345|idiopathic pulmonary fibrosis|conflations=DrugChemical+GeneProtein
    MONDO:0008345 = (not found)
HasLabel|MONDO:0021668|disorder involving pain|conflations=DrugChemical+GeneProtein
    MONDO:0021668 = (not found)
Resolves|MESH:D000375|conflations=DrugChemical+GeneProtein
    MESH:D000375 = (not found)
Resolves|MONDO:0004955|conflations=DrugChemical+GeneProtein
    MONDO:0004955 = (not found)
Resolves|MONDO:0005569|conflations=DrugChemical+GeneProtein
    MONDO:0005569 = (not found)
Resolves|MONDO:0008345|conflations=DrugChemical+GeneProtein
    MONDO:0008345 = (not found)
Resolves|MONDO:0021668|conflations=DrugChemical+GeneProtein
    MONDO:0021668 = (not found)
```

## Babel#86

Filed 2022-11-03: <https://github.com/NCATSTranslator/Babel/issues/86>

````text
Missing CHEBIs

There seem to be a lot of missing CHEBIs as found through Data Services...
Some examples:
```
CHEBI:12457
CHEBI:86461
CHEBI:23770
CHEBI:12146
CHEBI:1037
CHEBI:23649
CHEBI:12894
CHEBI:572
CHEBI:1614
CHEBI:9253
CHEBI:26504
CHEBI:24774
CHEBI:76940
CHEBI:22051
CHEBI:22421
CHEBI:714
CHEBI:10968
CHEBI:3298
CHEBI:20232
CHEBI:27172
CHEBI:74908
CHEBI:19659
CHEBI:1216
```

There seem to be about 20000 of them.  Spot checking a handful, these seem to be cases where maybe the CHEBI has a structure but doesn't appear in unichem.   This doesn't seem to be a new problem, as it's true in both dev and prod.
````

Statements to judge:

````text
Resolves|CHEBI:1037|conflations=DrugChemical+GeneProtein
    CHEBI:1037 = (in a clique called 2-formylbenzoic acid)
Resolves|CHEBI:10968|conflations=DrugChemical+GeneProtein
    CHEBI:10968 = (in a clique called (R)-acetoin)
Resolves|CHEBI:12146|conflations=DrugChemical+GeneProtein
    CHEBI:12146 = (in a clique called 5-methyltetrahydrofolate)
Resolves|CHEBI:1216|conflations=DrugChemical+GeneProtein
    CHEBI:1216 = (not found)
Resolves|CHEBI:12457|conflations=DrugChemical+GeneProtein
    CHEBI:12457 = (in a clique called N-acetyl-beta-D-glucosaminyl-(1->3)-beta-D-galactosyl-(1->4)-beta-D-glucosylceramide(d18:1(4E)))
Resolves|CHEBI:12894|conflations=DrugChemical+GeneProtein
    CHEBI:12894 = (in a clique called Ins(1,4,5)P3)
Resolves|CHEBI:1614|conflations=DrugChemical+GeneProtein
    CHEBI:1614 = (in a clique called 1D-3-O-methyl-myo-inositol)
Resolves|CHEBI:19659|conflations=DrugChemical+GeneProtein
    CHEBI:19659 = (in a clique called 2-hydroxyoctadecanoate)
Resolves|CHEBI:20232|conflations=DrugChemical+GeneProtein
    CHEBI:20232 = (in a clique called 3alpha,7alpha-dihydroxy-5beta-cholestan-26-oic acid)
Resolves|CHEBI:22051|conflations=DrugChemical+GeneProtein
    CHEBI:22051 = (in a clique called S-Hexylglutathione)
Resolves|CHEBI:22421|conflations=DrugChemical+GeneProtein
    CHEBI:22421 = (not found)
Resolves|CHEBI:23649|conflations=DrugChemical+GeneProtein
    CHEBI:23649 = (in a clique called dethiobiotin)
Resolves|CHEBI:23770|conflations=DrugChemical+GeneProtein
    CHEBI:23770 = (in a clique called dihydrostreptomycin 3'alpha-phosphate)
Resolves|CHEBI:24774|conflations=DrugChemical+GeneProtein
    CHEBI:24774 = (in a clique called 3-(imidazol-5-yl)lactic acid)
Resolves|CHEBI:26504|conflations=DrugChemical+GeneProtein
    CHEBI:26504 = (in a clique called quinoline-4,6-diol)
Resolves|CHEBI:27172|conflations=DrugChemical+GeneProtein
    CHEBI:27172 = (in a clique called Tylosin)
Resolves|CHEBI:3298|conflations=DrugChemical+GeneProtein
    CHEBI:3298 = (in a clique called cajanol)
Resolves|CHEBI:572|conflations=DrugChemical+GeneProtein
    CHEBI:572 = (in a clique called SAICAR)
Resolves|CHEBI:714|conflations=DrugChemical+GeneProtein
    CHEBI:714 = (in a clique called 11-deoxycortisol)
Resolves|CHEBI:74908|conflations=DrugChemical+GeneProtein
    CHEBI:74908 = (in a clique called PE(16:0/16:1(9Z)))
Resolves|CHEBI:76940|conflations=DrugChemical+GeneProtein
    CHEBI:76940 = (not found)
Resolves|CHEBI:86461|conflations=DrugChemical+GeneProtein
    CHEBI:86461 = (in a clique called LysoPC(6:0/0:0))
Resolves|CHEBI:9253|conflations=DrugChemical+GeneProtein
    CHEBI:9253 = (in a clique called Stavudine)
````

## Babel#101

Filed 2022-12-08: <https://github.com/NCATSTranslator/Babel/issues/101>

```text
Add normalization of Chemical Role

biolink is leaning towards chemical roles as nodes.  So we want to normalize their identifiers.   I'm not sure what all will get normalized, but it will at least be roles from CHEBI, and it's probably good enough just to add those in and expose them through NN for now.
```

Statements to judge:

```text
DoesNotResolveWith|CHEBI:18145|CHEBI:33229|conflations=DrugChemical+GeneProtein
    CHEBI:18145 = (R,R,R)-alpha-tocopherol; CHEBI:33229 = vitamin (role)
ResolvesWithType|biolink:ChemicalEntity|MESH:D005938|conflations=none
    MESH:D005938 = Glucocorticoids
ResolvesWithType|biolink:ChemicalEntity|MESH:D015415|conflations=none
    MESH:D015415 = Biomarkers
ResolvesWithType|biolink:ChemicalRole|CHEBI:23888|conflations=none
    CHEBI:23888 = (not found)
ResolvesWithType|biolink:ChemicalRole|CHEBI:24432|conflations=none
    CHEBI:24432 = (not found)
ResolvesWithType|biolink:ChemicalRole|CHEBI:33229|conflations=none
    CHEBI:33229 = vitamin (role)
ResolvesWithType|biolink:ChemicalRole|CHEBI:35469|conflations=none
    CHEBI:35469 = antidepressant
ResolvesWithType|biolink:ChemicalRole|CHEBI:35475|conflations=none
    CHEBI:35475 = non-steroidal anti-inflammatory drug
ResolvesWithType|biolink:ChemicalRole|CHEBI:35482|conflations=none
    CHEBI:35482 = opioid analgesic
ResolvesWithType|biolink:ChemicalRole|CHEBI:50906|conflations=none
    CHEBI:50906 = (not found)
ResolvesWithType|biolink:ChemicalRole|CHEBI:59163|conflations=none
    CHEBI:59163 = biomarker
ResolvesWithType|biolink:ChemicalRole|MESH:D000928|conflations=none
    MESH:D000928 = Antidepressive Agents
ResolvesWithType|biolink:SmallMolecule|CHEBI:18145|conflations=none
    CHEBI:18145 = (R,R,R)-alpha-tocopherol
ResolvesWith|CHEBI:35469|MESH:D000928|conflations=none
    CHEBI:35469 = antidepressant; MESH:D000928 = Antidepressive Agents
ResolvesWith|CHEBI:35475|MESH:D000894|conflations=none
    CHEBI:35475 = non-steroidal anti-inflammatory drug; MESH:D000894 = Anti-Inflammatory Agents, Non-Steroidal
ResolvesWith|CHEBI:35482|MESH:D000701|UMLS:C0002772|conflations=none
    CHEBI:35482 = opioid analgesic; MESH:D000701 = Analgesics, Opioid; UMLS:C0002772 = Analgesics, Opioid
Resolves|CHEBI:18145|conflations=DrugChemical+GeneProtein
    CHEBI:18145 = (R,R,R)-alpha-tocopherol
Resolves|CHEBI:23888|conflations=DrugChemical+GeneProtein
    CHEBI:23888 = (not found)
Resolves|CHEBI:24432|conflations=DrugChemical+GeneProtein
    CHEBI:24432 = (not found)
Resolves|CHEBI:33229|conflations=DrugChemical+GeneProtein
    CHEBI:33229 = vitamin (role)
Resolves|CHEBI:35469|conflations=DrugChemical+GeneProtein
    CHEBI:35469 = antidepressant
Resolves|CHEBI:35475|conflations=DrugChemical+GeneProtein
    CHEBI:35475 = non-steroidal anti-inflammatory drug
Resolves|CHEBI:35482|conflations=DrugChemical+GeneProtein
    CHEBI:35482 = opioid analgesic
Resolves|CHEBI:50906|conflations=DrugChemical+GeneProtein
    CHEBI:50906 = (not found)
Resolves|CHEBI:51086|conflations=DrugChemical+GeneProtein
    CHEBI:51086 = (not found)
Resolves|CHEBI:59163|conflations=DrugChemical+GeneProtein
    CHEBI:59163 = biomarker
Resolves|MESH:D000701|conflations=DrugChemical+GeneProtein
    MESH:D000701 = Analgesics, Opioid
Resolves|MESH:D000894|conflations=DrugChemical+GeneProtein
    MESH:D000894 = Anti-Inflammatory Agents, Non-Steroidal
Resolves|MESH:D000928|conflations=DrugChemical+GeneProtein
    MESH:D000928 = Antidepressive Agents
Resolves|MESH:D005938|conflations=DrugChemical+GeneProtein
    MESH:D005938 = Glucocorticoids
Resolves|MESH:D015415|conflations=DrugChemical+GeneProtein
    MESH:D015415 = Biomarkers
Resolves|UMLS:C0002772|conflations=DrugChemical+GeneProtein
    UMLS:C0002772 = Analgesics, Opioid
```

## Babel#259

Filed 2024-04-09: <https://github.com/NCATSTranslator/Babel/issues/259>

```text
How to handle obsolete GO terms (or obsolote terms in general)

How can we handle normalization of obsolete GO Terms? For example [GO:0055072](https://www.ebi.ac.uk/QuickGO/term/GO:0055072) is "obsolete iron ion homeostasis" and the webpage suggests it could be replaced by [GO:0006879](https://www.ebi.ac.uk/QuickGO/term/GO:0006879) or [GO:0060586](https://www.ebi.ac.uk/QuickGO/term/GO:0060586).
```

Statements to judge:

```text
ResolvesWith|GO:0006879|GO:0055072|conflations=DrugChemical+GeneProtein
    GO:0006879 = intracellular iron ion homeostasis; GO:0055072 = iron ion homeostasis
```

## Babel#280

Filed 2024-05-22: <https://github.com/NCATSTranslator/Babel/issues/280>

```text
Captopril not merging into drug

UMLS:C0006938 (Captopril) should I think be merging with RXCUI:308962 (A particular captopril dose)
```

Statements to judge:

```text
ResolvesWith|RXCUI:308962|UMLS:C0006938|conflations=DrugChemical+GeneProtein
    RXCUI:308962 = (in a clique called Captopril); UMLS:C0006938 = captopril
```

## Babel#367

Filed 2024-10-23: <https://github.com/NCATSTranslator/Babel/issues/367>

```text
Multiple cliques for ritodrine?

ritodrine: PUBCHEM.COMPOUND:33572,CHEBI:91775,CHEBI:156577

Even with drug/chemical conflation turned on, these do not resolve into a single clique.  As far as I can tell, none of them have an rxcui, which seems strange.
```

Statements to judge:

```text
ResolvesWith|CHEBI:156577|CHEBI:91775|PUBCHEM.COMPOUND:33572|conflations=DrugChemical+GeneProtein
    CHEBI:156577 = (1S,2R)-ritodrine; CHEBI:91775 = 4-[2-[[1-hydroxy-1-(4-hydroxyphenyl)propan-2-yl]amino]ethyl]phenol; PUBCHEM.COMPOUND:33572 = Ritodrine
```

## Babel#382

Filed 2024-12-28: <https://github.com/NCATSTranslator/Babel/issues/382>

```text
Unexpected: Neomycin isn't the main name for its clique

I was looking up an [ID for neomycin](https://nodenorm.ci.transltr.io/1.5/get_normalized_nodes?curie=UMLS%3AC0027603&conflate=true&drug_chemical_conflate=true&description=false&individual_types=false), and the main label for the clique was Framycetin. It looks like Framycetin (aka neomycin B) is a component of the better-known [neomycin](https://en.wikipedia.org/wiki/Neomycin).
```

Statements to judge:

```text
HasLabel|UMLS:C0027603|Neomycin|conflations=DrugChemical+GeneProtein
    UMLS:C0027603 = neomycin
```

## Babel#387

Filed 2025-01-07: <https://github.com/NCATSTranslator/Babel/issues/387>

````text
UMLS/NCIT: Amino Acid sequence?

I'm a little surprised that these aren't already merged?
```
{
  "UMLS:C0002518": {
    "id": {
      "identifier": "UMLS:C0002518",
      "label": "Amino Acid Sequence"
    },
    "equivalent_identifiers": [
      {
        "identifier": "UMLS:C0002518",
        "label": "Amino Acid Sequence"
      }
    ],
    "type": [
      "biolink:Polypeptide",
      "biolink:ChemicalEntityOrGeneOrGeneProduct",
      "biolink:ChemicalEntityOrProteinOrPolypeptide",
      "biolink:BiologicalEntity",
      "biolink:ThingWithTaxon",
      "biolink:NamedThing"
    ]
  },
  "NCIT:C13187": {
    "id": {
      "identifier": "NCIT:C13187",
      "label": "Amino Acid Sequence"
    },
    "equivalent_identifiers": [
      {
        "identifier": "NCIT:C13187",
        "label": "Amino Acid Sequence"
      }
    ],
    "type": [
      "biolink:AnatomicalEntity",
      "biolink:PhysicalEssence",
      "biolink:OrganismalEntity",
      "biolink:SubjectOfInvestigation",
      "biolink:BiologicalEntity",
      "biolink:ThingWithTaxon",
      "biolink:NamedThing",
      "biolink:PhysicalEssenceOrOccurrent"
    ],
    "information_content": 71.4
  }
}
```
````

Statements to judge:

````text
ResolvesWith|NCIT:C13187|UMLS:C0002518|conflations=DrugChemical+GeneProtein
    NCIT:C13187 = Amino Acid Sequence; UMLS:C0002518 = Amino Acid Sequence
````

## Babel#389

Filed 2025-01-07: <https://github.com/NCATSTranslator/Babel/issues/389>

```text
GO/UMLS

Looking at Bagel results, we do pretty poorly on molecular activity and it seems that this is largely due to a lack of mappings between GO and UMLS.  But I note that there are some such mappings in MRCONSO:

C0025723|ENG|P|L0025723|VC|S0421996|N|A11604048|||GO:0032259|GO|PT|GO:0032259|methylation|0|N|256|

Should we be including these?
```

Statements to judge:

```text
ResolvesWith|GO:0032259|UMLS:C0025723|conflations=DrugChemical+GeneProtein
    GO:0032259 = methylation; UMLS:C0025723 = Methylation
```

## Babel#390

Filed 2025-01-07: <https://github.com/NCATSTranslator/Babel/issues/390>

```text
UMLS and roles

We have two cliques for biomarker. One that uses CHEBI and MESH (CHEBI:59163) and one that just has UMLS:C0005516.  MRCONSO links the UMLS and MESH terms.    The CHEBI/MESH one is coming from the chemical clique.  
```

Statements to judge:

```text
ResolvesWith|CHEBI:35475|UMLS:C3536840|conflations=DrugChemical+GeneProtein
    CHEBI:35475 = non-steroidal anti-inflammatory drug; UMLS:C3536840 = Nonsteroidal Anti-inflammatory Drug [EPC]
ResolvesWith|CHEBI:59163|UMLS:C0005516|conflations=DrugChemical+GeneProtein
    CHEBI:59163 = biomarker; UMLS:C0005516 = Biological Markers
ResolvesWith|CHEBI:59163|UMLS:C0005516|conflations=none
    CHEBI:59163 = biomarker; UMLS:C0005516 = Biological Markers
```

## Babel#393

Filed 2025-01-08: <https://github.com/NCATSTranslator/Babel/issues/393>

````text
Neutrophils

```
{
  "UMLS:C0027950": {
    "id": {
      "identifier": "UMLS:C0027950",
      "label": "neutrophil"
    },
    "equivalent_identifiers": [
      {
        "identifier": "UMLS:C0027950",
        "label": "neutrophil"
      },
      {
        "identifier": "NCIT:C12533",
        "label": "Neutrophil"
      },
      {
        "identifier": "MESH:D009504",
        "label": "Neutrophils"
      }
    ],
    "type": [
      "biolink:Cell",
      "biolink:AnatomicalEntity",
      "biolink:PhysicalEssence",
      "biolink:OrganismalEntity",
      "biolink:SubjectOfInvestigation",
      "biolink:BiologicalEntity",
      "biolink:ThingWithTaxon",
      "biolink:NamedThing",
      "biolink:PhysicalEssenceOrOccurrent"
    ],
    "information_content": 79.9
  },
  "CL:0000775": {
    "id": {
      "identifier": "CL:0000775",
      "label": "neutrophil"
    },
    "equivalent_identifiers": [
      {
        "identifier": "CL:0000775",
        "label": "neutrophil"
      }
    ],
    "type": [
      "biolink:Cell",
      "biolink:AnatomicalEntity",
      "biolink:PhysicalEssence",
      "biolink:OrganismalEntity",
      "biolink:SubjectOfInvestigation",
      "biolink:BiologicalEntity",
      "biolink:ThingWithTaxon",
      "biolink:NamedThing",
      "biolink:PhysicalEssenceOrOccurrent"
    ],
    "information_content": 69.5
  }
}
```

We usually do OK going between CL and UMLS/MESH, not sure what's the problem here.
````

Statements to judge:

````text
ResolvesWith|CL:0000000|UMLS:C0007634|conflations=DrugChemical+GeneProtein
    CL:0000000 = cell; UMLS:C0007634 = Cells
ResolvesWith|CL:0000775|MESH:D009504|NCIT:C12533|UMLS:C0027950|conflations=DrugChemical+GeneProtein
    CL:0000775 = neutrophil; MESH:D009504 = Neutrophils; NCIT:C12533 = Neutrophil; UMLS:C0027950 = neutrophil
ResolvesWith|CL:0000775|MESH:D009504|conflations=DrugChemical+GeneProtein
    CL:0000775 = neutrophil; MESH:D009504 = Neutrophils
ResolvesWith|CL:0000775|MESH:D009504|conflations=none
    CL:0000775 = neutrophil; MESH:D009504 = Neutrophils
ResolvesWith|CL:0000775|NCIT:C12533|conflations=none
    CL:0000775 = neutrophil; NCIT:C12533 = Neutrophil
ResolvesWith|CL:0000775|UMLS:C0027950|conflations=DrugChemical+GeneProtein
    CL:0000775 = neutrophil; UMLS:C0027950 = neutrophil
ResolvesWith|CL:0000775|UMLS:C0027950|conflations=none
    CL:0000775 = neutrophil; UMLS:C0027950 = neutrophil
````

## Babel#406

Filed 2020-03-26: <https://github.com/NCATSTranslator/Babel/issues/406>

```text
CHEBI should normalize old identifiers

Example: ABACAVIR
https://www.ebi.ac.uk/chebi/searchId.do?chebiId=CHEBI:421707

This entry for abacavir lists multiple "secondary chebi ids": CHEBI:441792, CHEBI:2360, CHEBI:193608, CHEBI:520984, CHEBI:525912

If we pass these into nodenormalization, we don't get back CHEBI:421707, but we should.
```

Statements to judge:

```text
ResolvesWith|CHEBI:193608|CHEBI:2360|CHEBI:421707|CHEBI:441792|CHEBI:520984|CHEBI:525912|conflations=DrugChemical+GeneProtein
    CHEBI:193608 = (in a clique called Abacavir); CHEBI:2360 = (in a clique called Abacavir); CHEBI:421707 = abacavir; CHEBI:441792 = (in a clique called Abacavir); CHEBI:520984 = (in a clique called Abacavir); CHEBI:525912 = (in a clique called Abacavir)
ResolvesWith|CHEBI:193608|CHEBI:421707|conflations=DrugChemical+GeneProtein
    CHEBI:193608 = (in a clique called Abacavir); CHEBI:421707 = abacavir
ResolvesWith|CHEBI:193608|CHEBI:421707|conflations=none
    CHEBI:193608 = (in a clique called Abacavir); CHEBI:421707 = abacavir
ResolvesWith|CHEBI:2360|CHEBI:421707|conflations=DrugChemical+GeneProtein
    CHEBI:2360 = (in a clique called Abacavir); CHEBI:421707 = abacavir
ResolvesWith|CHEBI:2360|CHEBI:421707|conflations=none
    CHEBI:2360 = (in a clique called Abacavir); CHEBI:421707 = abacavir
ResolvesWith|CHEBI:421707|CHEBI:441792|conflations=DrugChemical+GeneProtein
    CHEBI:421707 = abacavir; CHEBI:441792 = (in a clique called Abacavir)
ResolvesWith|CHEBI:421707|CHEBI:441792|conflations=none
    CHEBI:421707 = abacavir; CHEBI:441792 = (in a clique called Abacavir)
ResolvesWith|CHEBI:421707|CHEBI:520984|conflations=DrugChemical+GeneProtein
    CHEBI:421707 = abacavir; CHEBI:520984 = (in a clique called Abacavir)
ResolvesWith|CHEBI:421707|CHEBI:520984|conflations=none
    CHEBI:421707 = abacavir; CHEBI:520984 = (in a clique called Abacavir)
ResolvesWith|CHEBI:421707|CHEBI:525912|conflations=DrugChemical+GeneProtein
    CHEBI:421707 = abacavir; CHEBI:525912 = (in a clique called Abacavir)
ResolvesWith|CHEBI:421707|CHEBI:525912|conflations=none
    CHEBI:421707 = abacavir; CHEBI:525912 = (in a clique called Abacavir)
```

## Babel#407

Filed 2024-06-12: <https://github.com/NCATSTranslator/Babel/issues/407>

```text
CHEBI:2386 returns null

I'm seeing an issue with the ARS normalization where CHEBI:2386 (which looks to be a "Secondary ChEBI ID" for paracetamol) returns null.
https://www.ebi.ac.uk/chebi/searchId.do?chebiId=CHEBI:2386

https://nodenormalization-sri.renci.org/1.4/get_normalized_nodes?curie=CHEBI%3A2386&conflate=true&drug_chemical_conflate=false&description=false
```

Statements to judge:

```text
ResolvesWith|CHEBI:2386|CHEBI:46195|conflations=DrugChemical+GeneProtein
    CHEBI:2386 = (in a clique called Acetaminophen); CHEBI:46195 = paracetamol
ResolvesWith|CHEBI:2386|CHEBI:46195|conflations=none
    CHEBI:2386 = (in a clique called Acetaminophen); CHEBI:46195 = paracetamol
Resolves|CHEBI:2386|conflations=DrugChemical+GeneProtein
    CHEBI:2386 = (in a clique called Acetaminophen)
Resolves|CHEBI:2386|conflations=GeneProtein
    CHEBI:2386 = (in a clique called Acetaminophen)
```

## Babel#520

Filed 2021-06-03: <https://github.com/NCATSTranslator/Babel/issues/520>

```text
MESH chemotherapy protocols

eg MESH:C038967

I don't think we're getting this in our chemical sweep right now.  I suspect that there's a good place for them in the new chemical hierarchy?
```

Statements to judge:

```text
ResolvesWith|MESH:C038967|NCIT:C9661|UMLS:C0078398|conflations=DrugChemical+GeneProtein
    MESH:C038967 = (not found); NCIT:C9661 = (not found); UMLS:C0078398 = VMCP protocol
Resolves|MESH:C038967|conflations=DrugChemical+GeneProtein
    MESH:C038967 = (not found)
```

## Babel#523

Filed 2021-07-30: <https://github.com/NCATSTranslator/Babel/issues/523>

```text
UMLS/GO?

UMLS:C1149827 is acetylcholinesterase activity, and so is GO:0003990, but we don't have this in NN
```

Statements to judge:

```text
ResolvesWithType|biolink:MolecularActivity|EC:3.1.1.7|conflations=DrugChemical+GeneProtein
    EC:3.1.1.7 = acetylcholinesterase
ResolvesWithType|biolink:MolecularActivity|GO:0003990|conflations=DrugChemical+GeneProtein
    GO:0003990 = acetylcholinesterase activity
ResolvesWithType|biolink:MolecularActivity|RHEA:17561|conflations=DrugChemical+GeneProtein
    RHEA:17561 = acetylcholine + H2O = choline + acetate + H(+)
ResolvesWithType|biolink:MolecularActivity|UMLS:C1149827|conflations=DrugChemical+GeneProtein
    UMLS:C1149827 = acetylcholinesterase activity
ResolvesWith|EC:3.1.1.7|GO:0003990|RHEA:17561|UMLS:C1149827|conflations=DrugChemical+GeneProtein
    EC:3.1.1.7 = acetylcholinesterase; GO:0003990 = acetylcholinesterase activity; RHEA:17561 = acetylcholine + H2O = choline + acetate + H(+); UMLS:C1149827 = acetylcholinesterase activity
ResolvesWith|GO:0003990|UMLS:C1149827|conflations=DrugChemical+GeneProtein
    GO:0003990 = acetylcholinesterase activity; UMLS:C1149827 = acetylcholinesterase activity
```

## Babel#526

Filed 2021-09-27: <https://github.com/NCATSTranslator/Babel/issues/526>

```text
Missing MOD2 mouse gene?

https://www.ncbi.nlm.nih.gov/gene/110357

There's no NCBIGene:110357 in the normalizer, but there should be...
```

Statements to judge:

```text
ResolvesWithType|biolink:Gene|NCBIGene:110357|conflations=DrugChemical+GeneProtein
    NCBIGene:110357 = (not found)
Resolves|NCBIGene:110357|conflations=DrugChemical+GeneProtein
    NCBIGene:110357 = (not found)
```

## Babel#527

Filed 2021-11-19: <https://github.com/NCATSTranslator/Babel/issues/527>

```text
GTOPDB & SmallMolecule

As noted by @andrewsu, GTOPDB:836 is showing up as a SmallMolecule, (it's coming that way out of automat, but that's because NN is tagging that entity as a SmallMolecule).

It looks like we're calling most gtopdb ligands smallmolecules, with a few being molecular mixtures.  But this one is CXCL11, which is a peptide.   We should take a look at the gtopdb classes and make a better mapping.    Probably we should move some of these over into protein/polypeptide.
```

Statements to judge:

```text
ResolvesWithType|biolink:Polypeptide|GTOPDB:836|conflations=DrugChemical+GeneProtein
    GTOPDB:836 = CXCL11
ResolvesWithType|biolink:Polypeptide|GTOPDB:836|conflations=none
    GTOPDB:836 = CXCL11
```

## Babel#528

Filed 2021-11-30: <https://github.com/NCATSTranslator/Babel/issues/528>

````text
Invalid OMIM identifiers

From @vemonet via slack:

> Hi @Chris Bizon (SRI, Ranking Agent), we are trying to use the NodeNormalization to resolve IDs, but there seems to be a number of typos
Namely for DOID:14330 (Parkinson), we get OMIM:PS168600 , but the right OMIM ID is OMIM:168600 (a "PS" has been added by the NodeNormalizer, which completely break the mapping)

It turns out that these PS omims are coming directly from DOID.   We are using the json file from doid's github, but the identifiers are also there in their obo and owl files.  It's a bit strange b/c not all the OMIMs are in that form:

```
<oboInOwl:hasDbXref rdf:datatype="http://www.w3.org/2001/XMLSchema#string">OMIM:PS607432</oboInOwl:hasDbXref>
<oboInOwl:hasDbXref rdf:datatype="http://www.w3.org/2001/XMLSchema#string">OMIM:300049</oboInOwl:hasDbXref>
```

I suppose that the thing to do is strip these PS when building the concordances for DOID (yuck).
````

Statements to judge:

````text
DoesNotResolveWith|DOID:14330|OMIM:PS168600|conflations=DrugChemical+GeneProtein
    DOID:14330 = Parkinson's disease; OMIM:PS168600 = (in a clique called Parkinson disease)
DoesNotResolve|OMIM:PS168600|conflations=DrugChemical+GeneProtein
    OMIM:PS168600 = (in a clique called Parkinson disease)
ResolvesWith|DOID:14330|OMIM:168600|conflations=DrugChemical+GeneProtein
    DOID:14330 = Parkinson's disease; OMIM:168600 = (in a clique called late-onset Parkinson disease)
ResolvesWith|DOID:14330|OMIM:168600|conflations=none
    DOID:14330 = Parkinson's disease; OMIM:168600 = (in a clique called late-onset Parkinson disease)
````

## Babel#530

Filed 2022-01-27: <https://github.com/NCATSTranslator/Babel/issues/530>

```text
Incorrect semantic types for UMLS IDs?

We've noticed a mismatch between the semantic type that the Node Normalizer gives us for the UMLS IDs, vs the biolink-mappings for semantic types from SEMMEDDB. Of course, there is something that feels off about the original SEMMEDDB semantic types for Phenylalanine and Tyrosine as well...


* the data in semmeddb: Phenylalanine `UMLS:C0031453` is [aapp](https://uts.nlm.nih.gov/uts/umls/semantic-network/T116), which the [biolink-model maps](https://github.com/biolink/biolink-model/blob/ca93f7ebd7fd52437b23a7195b51f54d74b81d37/biolink-model.yaml#L8233) to `Polypeptide`. Tyrosine `UMLS:C0041485` is [gngm](https://uts.nlm.nih.gov/uts/umls/semantic-network/T028), which [biolink-model maps](https://github.com/biolink/biolink-model/blob/ca93f7ebd7fd52437b23a7195b51f54d74b81d37/biolink-model.yaml#L7219) to `GenomicEntity`. The aapp and gngm assignments can be seen in [BioThings SEMMEDDB API's triples for Phenylalanine-converts_to-Tyrosine](https://biothings.ncats.io/semmeddb/query?q=subject.umls:C0031453%20AND%20object.umls:C0041485%20AND%20predicate:CONVERTS_TO). 
* the semantic types reported by SRI ID resolver. It reports both of the UMLS IDs as Protein ([phenylalanine](https://nodenormalization-sri.renci.org/1.2/get_normalized_nodes?curie=UMLS%3AC0031453&conflate=true), [tyrosine](https://nodenormalization-sri.renci.org/1.2/get_normalized_nodes?curie=UMLS%3AC0041485&conflate=true))
```

Statements to judge:

```text
ResolvesWithType|biolink:ChemicalEntity|UMLS:C0031453|conflations=none
    UMLS:C0031453 = phenylalanine
ResolvesWithType|biolink:ChemicalEntity|UMLS:C0041485|conflations=none
    UMLS:C0041485 = tyrosine
ResolvesWithType|biolink:SmallMolecule|MESH:D014443|conflations=none
    MESH:D014443 = Tyrosine
ResolvesWithType|biolink:SmallMolecule|UMLS:C0031453|conflations=none
    UMLS:C0031453 = phenylalanine
ResolvesWithType|biolink:SmallMolecule|UMLS:C0041485|conflations=none
    UMLS:C0041485 = tyrosine
ResolvesWith|CHEBI:17295|MESH:D010649|UMLS:C0031453|conflations=none
    CHEBI:17295 = L-phenylalanine; MESH:D010649 = Phenylalanine; UMLS:C0031453 = phenylalanine
ResolvesWith|CHEBI:17895|DRUGBANK:DB00135|conflations=none
    CHEBI:17895 = L-tyrosine; DRUGBANK:DB00135 = (in a clique called tyrosine)
ResolvesWith|CHEBI:17895|MESH:D014443|conflations=none
    CHEBI:17895 = L-tyrosine; MESH:D014443 = Tyrosine
ResolvesWith|CHEBI:17895|UMLS:C0041485|conflations=none
    CHEBI:17895 = L-tyrosine; UMLS:C0041485 = tyrosine
```

## Babel#532

Filed 2022-04-01: <https://github.com/NCATSTranslator/Babel/issues/532>

```text
Beta Sitosterol is being incompletely mapped

As noted in [this issue](https://github.com/NCATSTranslator/testing/issues/185#issuecomment-1086102739), it seems like the UMLS entry for Beta Sitosterol (`UMLS:C0106127`) is not being mapped into the clique for `CHEMBL.COMPOUND:CHEMBL221542`, `PUBCHEM.COMPOUND:222284`, etc.

Links:
* https://nodenormalization-sri.renci.org/1.2/get_normalized_nodes?curie=UMLS:C0106127
* https://nodenormalization-sri.renci.org/1.2/get_normalized_nodes?curie=CHEMBL.COMPOUND:CHEMBL221542
* https://uts.nlm.nih.gov/uts/umls/concept/C0106127
```

Statements to judge:

```text
ResolvesWith|CHEBI:176889|PUBCHEM.COMPOUND:222284|conflations=DrugChemical+GeneProtein
    CHEBI:176889 = B-sitosterol; PUBCHEM.COMPOUND:222284 = (-)-beta-Sitosterol
ResolvesWith|CHEBI:27693|CHEMBL.COMPOUND:CHEMBL221542|UMLS:C0106127|conflations=DrugChemical+GeneProtein
    CHEBI:27693 = sitosterol; CHEMBL.COMPOUND:CHEMBL221542 = BETA-SITOSTEROL; UMLS:C0106127 = beta sitosterol
ResolvesWith|CHEMBL.COMPOUND:CHEMBL221542|PUBCHEM.COMPOUND:222284|UMLS:C0106127|conflations=none
    CHEMBL.COMPOUND:CHEMBL221542 = BETA-SITOSTEROL; PUBCHEM.COMPOUND:222284 = (-)-beta-Sitosterol; UMLS:C0106127 = beta sitosterol
ResolvesWith|CHEMBL.COMPOUND:CHEMBL221542|UMLS:C0106127|conflations=DrugChemical+GeneProtein
    CHEMBL.COMPOUND:CHEMBL221542 = BETA-SITOSTEROL; UMLS:C0106127 = beta sitosterol
ResolvesWith|CHEMBL.COMPOUND:CHEMBL221542|UMLS:C0106127|conflations=none
    CHEMBL.COMPOUND:CHEMBL221542 = BETA-SITOSTEROL; UMLS:C0106127 = beta sitosterol
ResolvesWith|PUBCHEM.COMPOUND:222284|UMLS:C0106127|conflations=DrugChemical+GeneProtein
    PUBCHEM.COMPOUND:222284 = (-)-beta-Sitosterol; UMLS:C0106127 = beta sitosterol
ResolvesWith|PUBCHEM.COMPOUND:222284|UMLS:C0106127|conflations=none
    PUBCHEM.COMPOUND:222284 = (-)-beta-Sitosterol; UMLS:C0106127 = beta sitosterol
```

## Babel#538

Filed 2022-08-09: <https://github.com/NCATSTranslator/Babel/issues/538>

```text
UMLS:C1562036 is not resolving

In the BTE results linked here, (https://arax.ncats.io/?r=5f949fee-e4aa-4200-97e1-29e573e158ba), the second result is not resolving. It's UMLS:C1562036. 
```

Statements to judge:

```text
ResolvesWith|MESH:D065095|UMLS:C1562036|conflations=DrugChemical+GeneProtein
    MESH:D065095 = (not found); UMLS:C1562036 = Calcineurin inhibitor
Resolves|UMLS:C1562036|conflations=DrugChemical+GeneProtein
    UMLS:C1562036 = Calcineurin inhibitor
```

## Babel#541

Filed 2023-02-03: <https://github.com/NCATSTranslator/Babel/issues/541>

```text
investigate missed drug mappings between UMLS and MESH

Node Normalizer currently reports no mappings to MESH for tamoxifen: https://nodenormalization-sri.renci.org/1.3/get_normalized_nodes?curie=UMLS:C0039286. But the UMLS metathesaurus browser does include MESH mapping (https://uts.nlm.nih.gov/uts/umls/concept/C0039286 -> [D013629](https://uts.nlm.nih.gov/uts/umls/vocabulary/MSH/D013629))

Same applies to ribavirin:
* https://nodenormalization-sri.renci.org/1.3/get_normalized_nodes?curie=UMLS:C0035525
* https://uts.nlm.nih.gov/uts/umls/concept/C0035525 ->[D012254](https://uts.nlm.nih.gov/uts/umls/vocabulary/MSH/D012254)

and levodopa
* https://nodenormalization-sri.renci.org/1.3/get_normalized_nodes?curie=UMLS:C0023570
* https://uts.nlm.nih.gov/uts/umls/concept/C0023570 -> [D007980](https://uts.nlm.nih.gov/uts/umls/vocabulary/MSH/D007980)
```

Statements to judge:

```text
ResolvesWith|MESH:D007980|UMLS:C0023570|conflations=DrugChemical+GeneProtein
    MESH:D007980 = Levodopa; UMLS:C0023570 = levodopa
ResolvesWith|MESH:D012254|UMLS:C0035525|conflations=DrugChemical+GeneProtein
    MESH:D012254 = Ribavirin; UMLS:C0035525 = ribavirin
ResolvesWith|MESH:D013629|UMLS:C0039286|conflations=DrugChemical+GeneProtein
    MESH:D013629 = Tamoxifen; UMLS:C0039286 = tamoxifen
```

## Babel#547

Filed 2023-06-08: <https://github.com/NCATSTranslator/Babel/issues/547>

```text
Two cliques for Coenzyme A

we noticed at the Relay today that the SRI Node Normalizer seems to have two cliques that both represent the concept 'Coenzyme A':

https://nodenorm.transltr.io/1.3/get_normalized_nodes?curie=PUBCHEM.COMPOUND:6816
https://nodenorm.transltr.io/1.3/get_normalized_nodes?curie=PUBCHEM.COMPOUND:87642

should these be merged to one clique?
```

Statements to judge:

```text
DoesNotResolveWith|PUBCHEM.COMPOUND:6816|PUBCHEM.COMPOUND:87642|conflations=DrugChemical+GeneProtein
    PUBCHEM.COMPOUND:6816 = C21H36N7O16P3S; PUBCHEM.COMPOUND:87642 = Coenzyme A
ResolvesWith|PUBCHEM.COMPOUND:6816|PUBCHEM.COMPOUND:87642|conflations=none
    PUBCHEM.COMPOUND:6816 = C21H36N7O16P3S; PUBCHEM.COMPOUND:87642 = Coenzyme A
```

## Babel#553

Filed 2024-05-01: <https://github.com/NCATSTranslator/Babel/issues/553>

````text
is Tylenol no longer synonymized with acetaminophen/paracetamol?

In our Team Expander Agent all-hands meeting today, it was pointed out that the current SRI node normalizer no longer seems to normalize `UMLS:C0699142` ("Tylenol") to the various nodes for acetaminophen or paracetamol. For example:
```
curl -X GET https://nodenormalization-sri.renci.org/get_normalized_nodes?curie=UMLS:C0699142 -H 'Content-Type: application/json'
{"UMLS:C0699142":{"id":{"identifier":"RXCUI:202433","label":"Tylenol"},"equivalent_identifiers":[{"identifier":"RXCUI:202433"},{"identifier":"UMLS:C0699142","label":"Tylenol"}],"type":["biolink:Drug","biolink:MolecularMixture","biolink:ChemicalMixture","biolink:ChemicalEntity","biolink:NamedThing","biolink:ChemicalOrDrugOrTreatment","biolink:OntologyClass","biolink:PhysicalEssence","biolink:ChemicalEntityOrGeneOrGeneProduct","biolink:ChemicalEntityOrProteinOrPolypeptide","biolink:PhysicalEssenceOrOc
```
Is this intentional?  Why is tylenol not semantically equivalent to paracetamol or acetaminophen?  DrugBank seems to think that it is:
![Screenshot 2024-05-01 at 1 28 30\u202fPM](https://github.com/TranslatorSRI/Babel/assets/5562107/13a4fda3-d05b-4b50-98b6-20995b6045ee)
````

Statements to judge:

````text
ResolvesWith|CHEBI:46195|RXCUI:202433|conflations=DrugChemical+GeneProtein
    CHEBI:46195 = paracetamol; RXCUI:202433 = (in a clique called Acetaminophen)
ResolvesWith|CHEBI:46195|UMLS:C0699142|conflations=DrugChemical+GeneProtein
    CHEBI:46195 = paracetamol; UMLS:C0699142 = Tylenol
ResolvesWith|PUBCHEM.COMPOUND:1983|UMLS:C0699142|conflations=DrugChemical+GeneProtein
    PUBCHEM.COMPOUND:1983 = Acetaminophen; UMLS:C0699142 = Tylenol
````

## Babel#554

Filed 2024-07-11: <https://github.com/NCATSTranslator/Babel/issues/554>

````text
'Technetium Tc-99m Albumin Aggregated' is split into two cliques

we noticed that the SRI node normalizer appears to miss merging `CHEMBL.COMPOUND:CHEMBL1201522` with the `MESH:D013668` clique, though as far as we can tell those concepts are equivalent. 

https://nodenormalization-sri.renci.org/get_normalized_nodes?curie=MESH:D013668
```
{
   "MESH:D013668":{
      "id":{
         "identifier":"MESH:D013668",
         "label":"Technetium Tc 99m Aggregated Albumin"
      },
      "equivalent_identifiers":[
         {
            "identifier":"MESH:D013668",
            "label":"Technetium Tc 99m Aggregated Albumin"
         },
         {
            "identifier":"UMLS:C0039415",
            "label":"Technetium Tc 99m Aggregated Albumin"
         },
         {
            "identifier":"DRUGBANK:DB09447"
         }
      ],
      "type":[
         "biolink:ChemicalEntity",
         "biolink:NamedThing",
         "biolink:PhysicalEssence",
         "biolink:ChemicalOrDrugOrTreatment",
         "biolink:ChemicalEntityOrGeneOrGeneProduct",
         "biolink:ChemicalEntityOrProteinOrPolypeptide",
         "biolink:PhysicalEssenceOrOccurrent"
      ]
   }
}
```
https://nodenormalization-sri.renci.org/get_normalized_nodes?curie=CHEMBL.COMPOUND:CHEMBL1201522
```
{
   "CHEMBL.COMPOUND:CHEMBL1201522":{
      "id":{
         "identifier":"CHEMBL.COMPOUND:CHEMBL1201522",
         "label":"TECHNETIUM TC 99M ALBUMIN AGGREGATED"
      },
      "equivalent_identifiers":[
         {
            "identifier":"CHEMBL.COMPOUND:CHEMBL1201522",
            "label":"TECHNETIUM TC 99M ALBUMIN AGGREGATED"
         }
      ],
      "type":[
         "biolink:ChemicalEntity",
         "biolink:NamedThing",
         "biolink:PhysicalEssence",
         "biolink:ChemicalOrDrugOrTreatment",
         "biolink:ChemicalEntityOrGeneOrGeneProduct",
         "biolink:ChemicalEntityOrProteinOrPolypeptide",
         "biolink:PhysicalEssenceOrOccurrent"
      ]
   }
}
```
just thought we would report this for future improvements!
````

Statements to judge:

````text
ResolvesWith|CHEMBL.COMPOUND:CHEMBL1201522|MESH:D013668|conflations=DrugChemical+GeneProtein
    CHEMBL.COMPOUND:CHEMBL1201522 = TECHNETIUM TC 99M ALBUMIN AGGREGATED; MESH:D013668 = Technetium Tc 99m Aggregated Albumin
ResolvesWith|CHEMBL.COMPOUND:CHEMBL1201522|MESH:D013668|conflations=none
    CHEMBL.COMPOUND:CHEMBL1201522 = TECHNETIUM TC 99M ALBUMIN AGGREGATED; MESH:D013668 = Technetium Tc 99m Aggregated Albumin
````

## Babel#555

Filed 2024-09-04: <https://github.com/NCATSTranslator/Babel/issues/555>

```text
seizure merged with epilepsy

HP:0001250 (Seizure) is now part of the MONDO:0005027 (Epilepsy) clique, which is undesirable.  I suspect that this is b/c of some UMLS junk.
```

Statements to judge:

```text
DoesNotResolveWith|HP:0001250|MONDO:0005027|conflations=DrugChemical+GeneProtein
    HP:0001250 = Seizure; MONDO:0005027 = epilepsy
DoesNotResolveWith|HP:0001250|MONDO:0005027|conflations=none
    HP:0001250 = Seizure; MONDO:0005027 = epilepsy
```

## Babel#558

Filed 2025-03-03: <https://github.com/NCATSTranslator/Babel/issues/558>

```text
Node Normalizer not merging two bodies of terms for arginine

CHEBI:29016 and CHEBI:16467 are both arginine but map to two different bodies of terms - not sure if this is symptomatic of a larger issue. Worth looking into why these are not combined.
```

Statements to judge:

```text
DoesNotResolveWith|CHEBI:16467|CHEBI:29016|conflations=DrugChemical+GeneProtein
    CHEBI:16467 = L-arginine; CHEBI:29016 = arginine
ResolvesWith|CHEBI:16467|CHEBI:29016|conflations=DrugChemical+GeneProtein
    CHEBI:16467 = L-arginine; CHEBI:29016 = arginine
```

## Babel#559

Filed 2025-06-03: <https://github.com/NCATSTranslator/Babel/issues/559>

```text
Check conflation/clique assignment of omeprazole and esomeprazole

- In NodeNorm Dev, the entity for [CHEBI:50275](https://nodenormalization-sri.renci.org/get_normalized_nodes?curie=CHEBI:50275&conflate=true&drug_chemical_conflate=true&description=false) has labels/IDs for BOTH esomeprazole and omeprazole. I think they're being conflated/treated as the same entity.
- However, [asset 618](https://github.com/NCATSTranslator/Tests/blob/main/test_assets/Asset_618.json) uses [CHEBI:7772](https://nodenormalization-sri.renci.org/get_normalized_nodes?curie=CHEBI:7772&conflate=true&drug_chemical_conflate=true&description=false) as omeprazole, which is in a clique by itself (no equivalent IDs)...

Originally from @colleenxu in Tests repo.  
```

Statements to judge:

```text
DoesNotResolveWith|CHEBI:50275|CHEBI:77260|conflations=DrugChemical+GeneProtein
    CHEBI:50275 = esomeprazole; CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole
DoesNotResolveWith|CHEBI:50275|CHEBI:7772|conflations=DrugChemical+GeneProtein
    CHEBI:50275 = esomeprazole; CHEBI:7772 = omeprazole
DoesNotResolveWith|CHEBI:50275|PUBCHEM.COMPOUND:4594|conflations=DrugChemical+GeneProtein
    CHEBI:50275 = esomeprazole; PUBCHEM.COMPOUND:4594 = Prilosec
DoesNotResolveWith|CHEBI:77260|GTOPDB:5488|conflations=DrugChemical+GeneProtein
    CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole; GTOPDB:5488 = esomeprazole
HasLabel|CHEBI:50275|Esomeprazole|conflations=DrugChemical+GeneProtein
    CHEBI:50275 = esomeprazole
HasLabel|CHEBI:77260|Omeprazole|conflations=DrugChemical+GeneProtein
    CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole
ResolvesWith|CHEBI:50275|GTOPDB:5488|conflations=DrugChemical+GeneProtein
    CHEBI:50275 = esomeprazole; GTOPDB:5488 = esomeprazole
ResolvesWith|CHEBI:77260|CHEBI:7772|conflations=DrugChemical
    CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole; CHEBI:7772 = omeprazole
ResolvesWith|CHEBI:7772|DRUGBANK:DB00338|conflations=DrugChemical+GeneProtein
    CHEBI:7772 = omeprazole; DRUGBANK:DB00338 = Omeprazole
ResolvesWith|CHEBI:7772|PUBCHEM.COMPOUND:4594|conflations=DrugChemical+GeneProtein
    CHEBI:7772 = omeprazole; PUBCHEM.COMPOUND:4594 = Prilosec
Resolves|CHEBI:50275|conflations=DrugChemical+GeneProtein
    CHEBI:50275 = esomeprazole
Resolves|CHEBI:77260|conflations=DrugChemical+GeneProtein
    CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole
Resolves|CHEBI:7772|conflations=DrugChemical+GeneProtein
    CHEBI:7772 = omeprazole
```

## Babel#566

Filed 2025-09-10: <https://github.com/NCATSTranslator/Babel/issues/566>

````text
why did the type of `CHEMBL.COMPOUND:CHEMBL339829` change from `SmallMolecule` to `ChemicalEntity`?

In the `2025mar31` build of Babel, the identifier `CHEMBL.COMPOUND:CHEMBL339829` had Biolink type `SmallMolecule`, as shown in this excerpt from the `SmallMolecule.txt` compendia file:
```
{
  "type": "biolink:SmallMolecule",
  "ic": null,
  "identifiers": [
    {
      "i": "CHEMBL.COMPOUND:CHEMBL339829",
      "l": "CHEMBL339829",
      "d": [],
      "t": []
    },
    {
      "i": "INCHIKEY:FDLLLPKSSLZELX-FMQUCBEESA-N",
      "d": [],
      "t": []
    }
  ],
  "preferred_name": "",
  "taxa": []
}
```
but in the draft `2025sep1` build of Babel, it seems to have changed to `ChemicalEntity`: 
```
{
  "type": "biolink:ChemicalEntity",
  "ic": null,
  "identifiers": [
    {
      "i": "CHEMBL.COMPOUND:CHEMBL339829",
      "l": "",
      "d": [],
      "t": []
    },
    {
      "i": "INCHIKEY:FDLLLPKSSLZELX-FMQUCBEESA-N",
      "l": "",
      "d": [],
      "t": []
    }
  ],
  "preferred_name": "",
  "taxa": []
}
```
But ChEMBL annotates this compound as a "small molecule", which would seem to be consistent with its MW (371.38 g/mol):

<img width="1882" height="806" alt="Image" src="https://github.com/user-attachments/assets/380282d2-c4db-4612-8256-50658a5ab674" />

I am not sure this is a bug. But I thought I would bring it up here, for someone on the Babel team to have a look.
````

Statements to judge:

````text
ResolvesWithType|biolink:SmallMolecule|CHEMBL.COMPOUND:CHEMBL339829|conflations=DrugChemical+GeneProtein
    CHEMBL.COMPOUND:CHEMBL339829 = (in a clique called Benzenesulfonamide, 4-((1,6-dihydro-5-hydroxy-6-oxo-3-pyridinyl)azo)-N-2-pyridinyl-)
ResolvesWithType|biolink:SmallMolecule|CHEMBL.COMPOUND:CHEMBL339829|conflations=none
    CHEMBL.COMPOUND:CHEMBL339829 = (in a clique called Benzenesulfonamide, 4-((1,6-dihydro-5-hydroxy-6-oxo-3-pyridinyl)azo)-N-2-pyridinyl-)
ResolvesWith|CHEMBL.COMPOUND:CHEMBL339829|INCHIKEY:FDLLLPKSSLZELX-FMQUCBEESA-N|conflations=none
    CHEMBL.COMPOUND:CHEMBL339829 = (in a clique called Benzenesulfonamide, 4-((1,6-dihydro-5-hydroxy-6-oxo-3-pyridinyl)azo)-N-2-pyridinyl-); INCHIKEY:FDLLLPKSSLZELX-FMQUCBEESA-N = (in a clique called Benzenesulfonamide, 4-((1,6-dihydro-5-hydroxy-6-oxo-3-pyridinyl)azo)-N-2-pyridinyl-)
````

## Babel#567

Filed 2025-09-10: <https://github.com/NCATSTranslator/Babel/issues/567>

````text
why is identifier `UMLS:C0000657` marked as a `Protein`?

In the `2025sep1` draft build of Babel, the clique with preferred identifier `UMLS:C0000657` has Biolink type `Protein`:
```
{
  "type": "biolink:Protein",
  "ic": null,
  "identifiers": [
    {
      "i": "UMLS:C0000657",
      "l": "7SL RNA",
      "d": [],
      "t": []
    },
    {
      "i": "MESH:C115990",
      "l": "7SL RNA",
      "d": [],
      "t": []
    }
  ],
  "preferred_name": "7SL RNA",
  "taxa": []
}
```
But this CUI refers to "7SL RNA", which, per the UMLS metathesaurus (2025AA release), seems to be an RNA, not a polypeptide:
https://uts.nlm.nih.gov/uts/umls/concept/C0000657

I am uncertain if this is a bug in Babel; it's type assignment may be because in UMLS2025AA, this CUI has a TUI annotation `T116` ("Amino Acid, Peptide, or Protein"). But I thought I would bring it up for review.
````

Statements to judge:

````text
ResolvesWithType|biolink:NucleicAcidEntity|UMLS:C0000657|conflations=DrugChemical+GeneProtein
    UMLS:C0000657 = 7SL RNA
ResolvesWithType|biolink:RNAProduct|UMLS:C0000657|conflations=none
    UMLS:C0000657 = 7SL RNA
ResolvesWith|MESH:C115990|UMLS:C0000657|conflations=DrugChemical+GeneProtein
    MESH:C115990 = 7SL RNA; UMLS:C0000657 = 7SL RNA
````

## Babel#580

Filed 2021-05-25: <https://github.com/NCATSTranslator/Babel/issues/580>

````text
Missing OMIM/DOID

IN the new version of normalization, there are about 25 identifiers that are not showing up in the final output for disease/phenotpyic feature.

```
DOID:0060320
DOID:0060321
DOID:0111946
DOID:11086
DOID:11282
DOID:11772
DOID:12143
DOID:1283
DOID:1392
DOID:14070
DOID:1607
DOID:1920
DOID:2058
DOID:4377
DOID:4379
DOID:9341
OMIM:114580
OMIM:177800
OMIM:212050
OMIM:607644
OMIM:613108
OMIM:613956
OMIM:614162
OMIM:615527
OMIM:616445
```

This happens as follows: during merge, these get glommed together with an HP.   In many cases, this seems entirely legitimate.

During type assignment, this gets turned into a phenotypic feature (no mondo + HP)...

During output, it is recognized that OMIM, DOID are not valid identifier prefixes for phenotypes and they are stripped out.

---

Fundamentally, this represents differing views across vocabularies on the type of a disease/phenotype.  DOID really think that hypoglycemic coma is a disease, even if everybody else says it's a phenotype.

--

Options:

1. Update phenotypic feature in the biolink model to include DOID and OMIM as valid prefixes.  This is basically saying that we think that DOID and OMIM have misclassified these entities.

2. Make DOID / OMIM + HP come out as Disease nodes.  This is saying that we think uniformly that HP (and possibly UMLS, etc) have misclassified them.

3. As is, we say that these are incompatible, forget about them.
````

Statements to judge:

````text
Resolves|DOID:0060320|conflations=DrugChemical+GeneProtein
    DOID:0060320 = (not found)
Resolves|DOID:0060321|conflations=DrugChemical+GeneProtein
    DOID:0060321 = umbilical hernia
Resolves|DOID:0111946|conflations=DrugChemical+GeneProtein
    DOID:0111946 = immunodeficiency 31C
Resolves|DOID:11086|conflations=DrugChemical+GeneProtein
    DOID:11086 = (not found)
Resolves|DOID:11282|conflations=DrugChemical+GeneProtein
    DOID:11282 = (not found)
Resolves|DOID:11772|conflations=DrugChemical+GeneProtein
    DOID:11772 = (not found)
Resolves|DOID:12143|conflations=DrugChemical+GeneProtein
    DOID:12143 = (not found)
Resolves|DOID:1283|conflations=DrugChemical+GeneProtein
    DOID:1283 = (not found)
Resolves|DOID:1392|conflations=DrugChemical+GeneProtein
    DOID:1392 = (not found)
Resolves|DOID:14070|conflations=DrugChemical+GeneProtein
    DOID:14070 = (not found)
Resolves|DOID:1607|conflations=DrugChemical+GeneProtein
    DOID:1607 = (not found)
Resolves|DOID:1920|conflations=DrugChemical+GeneProtein
    DOID:1920 = (not found)
Resolves|DOID:2058|conflations=DrugChemical+GeneProtein
    DOID:2058 = chronic mucocutaneous candidiasis
Resolves|DOID:4377|conflations=DrugChemical+GeneProtein
    DOID:4377 = (not found)
Resolves|DOID:4379|conflations=DrugChemical+GeneProtein
    DOID:4379 = (not found)
Resolves|DOID:9341|conflations=DrugChemical+GeneProtein
    DOID:9341 = (not found)
Resolves|OMIM:114580|conflations=DrugChemical+GeneProtein
    OMIM:114580 = (in a clique called candidiasis, familial, 1)
Resolves|OMIM:177800|conflations=DrugChemical+GeneProtein
    OMIM:177800 = (not found)
Resolves|OMIM:212050|conflations=DrugChemical+GeneProtein
    OMIM:212050 = (in a clique called predisposition to invasive fungal disease due to CARD9 deficiency)
Resolves|OMIM:607644|conflations=DrugChemical+GeneProtein
    OMIM:607644 = (in a clique called candidiasis, familial, 3)
Resolves|OMIM:613108|conflations=DrugChemical+GeneProtein
    OMIM:613108 = (in a clique called candidiasis, familial, 4)
Resolves|OMIM:613956|conflations=DrugChemical+GeneProtein
    OMIM:613956 = (in a clique called candidiasis, familial, 6)
Resolves|OMIM:614162|conflations=DrugChemical+GeneProtein
    OMIM:614162 = (in a clique called autoimmune enteropathy and endocrinopathy - susceptibility to chronic infections syndrome)
Resolves|OMIM:615527|conflations=DrugChemical+GeneProtein
    OMIM:615527 = (in a clique called candidiasis, familial, 8)
Resolves|OMIM:616445|conflations=DrugChemical+GeneProtein
    OMIM:616445 = (in a clique called candidiasis, familial, 9)
````

## Babel#581

Filed 2021-03-03: <https://github.com/NCATSTranslator/Babel/issues/581>

```text
CL merging

There are a handful of CLs that are getting merged together. I think that this must be due to some internal CL xrefs?  Not sure....
```

Statements to judge:

```text
DoesNotResolveWith|CL:0002382|CL:0002383|conflations=DrugChemical+GeneProtein
    CL:0002382 = multinucleate conidium; CL:0002383 = conidium of conidiophore head
```

## Babel#595

Filed 2025-10-14: <https://github.com/NCATSTranslator/Babel/issues/595>

```text
Ribosome

We have two cliques, should be one:
[GO:0005840](http://purl.obolibrary.org/obo/GO_0005840)
[MESH:D012270](https://id.nlm.nih.gov/mesh/D012270.html)
```

Statements to judge:

```text
ResolvesWith|GO:0005840|MESH:D012270|conflations=DrugChemical+GeneProtein
    GO:0005840 = ribosome; MESH:D012270 = Ribosomes
ResolvesWith|GO:0005840|MESH:D012270|conflations=none
    GO:0005840 = ribosome; MESH:D012270 = Ribosomes
```

## Babel#637

Filed 2022-09-01: <https://github.com/NCATSTranslator/Babel/issues/637>

```text
Missing brand name in name resolution service

Hi, querying the API, i don't get a suggestion for the label "Ongentys" , which is a brand/synonym for OPICAPONE https://pubchem.ncbi.nlm.nih.gov/compound/135565903 
```

Statements to judge:

```text
ResolvesWith|CHEBI:9927|RXCUI:1656336|conflations=DrugChemical+GeneProtein
    CHEBI:9927 = valsartan; RXCUI:1656336 = (in a clique called Entresto)
ResolvesWith|DRUGBANK:DB00083|MESH:C542869|conflations=DrugChemical+GeneProtein
    DRUGBANK:DB00083 = (in a clique called botulinum toxin type A); MESH:C542869 = abobotulinumtoxinA
ResolvesWith|MESH:D022242|UMLS:C0876134|conflations=DrugChemical+GeneProtein
    MESH:D022242 = Pneumococcal Vaccines; UMLS:C0876134 = Prevnar
SearchByName|biktarvy|RXCUI:1999667
    RXCUI:1999667 = (in a clique called bictegravir 50 MG / emtricitabine 200 MG / tenofovir alafenamide 25 MG Oral Tablet)
SearchByName|botox|DRUGBANK:DB00083
    DRUGBANK:DB00083 = (in a clique called botulinum toxin type A)
SearchByName|entresto|RXCUI:1656336
    RXCUI:1656336 = (in a clique called Entresto)
SearchByName|gardasil|RXCUI:659877
    RXCUI:659877 = (in a clique called Gardasil)
SearchByName|januvia|CHEBI:40237
    CHEBI:40237 = sitagliptin
SearchByName|kaftrio|CHEBI:234517
    CHEBI:234517 = Tezacaftor
SearchByName|ongentys|PUBCHEM.COMPOUND:135565903
    PUBCHEM.COMPOUND:135565903 = Opicapone
SearchByName|paxlovid|CHEBI:192712
    CHEBI:192712 = Paxlovid
SearchByName|prevnar|UMLS:C0876134
    UMLS:C0876134 = Prevnar
SearchByName|sertraline tablets|PUBCHEM.COMPOUND:68617
    PUBCHEM.COMPOUND:68617 = Sertraline
SearchByName|sertraline|PUBCHEM.COMPOUND:68617
    PUBCHEM.COMPOUND:68617 = Sertraline
SearchByName|spikevax|RXCUI:2601552
    RXCUI:2601552 = (in a clique called Famtozinameran)
SearchByName|symbicort|CHEBI:5147
    CHEBI:5147 = formoterol
SearchByName|trikafta|PUBCHEM.COMPOUND:165363555
    PUBCHEM.COMPOUND:165363555 = Trikafta
SearchByName|xeplion|PUBCHEM.COMPOUND:115237
    PUBCHEM.COMPOUND:115237 = Paliperidone
```

## Babel#681

Filed 2026-03-02: <https://github.com/NCATSTranslator/Babel/issues/681>

```text
CHEBI:59283 fails to normalize

https://nodenormalization-sri.renci.org/1.5/get_normalized_nodes?curie=CHEBI%3A59283&conflate=true&drug_chemical_conflate=true&description=false&individual_types=false&include_taxa=true

it doesn't seem to be obsoleted...
https://www.ebi.ac.uk/ols4/ontologies/chebi/classes/http%253A%252F%252Fpurl.obolibrary.org%252Fobo%252FCHEBI_59283
```

Statements to judge:

```text
Resolves|CHEBI:59283|conflations=DrugChemical+GeneProtein
    CHEBI:59283 = (not found)
```

## Babel#708

Filed 2026-04-13: <https://github.com/NCATSTranslator/Babel/issues/708>

```text
Chem/Drug MESH IDs put into OrganismTaxon clique

From the [pubtator first-pass ingest](https://github.com/NCATSTranslator/translator-ingests/pull/354) (also noted in [updated comment here](https://github.com/NCATSTranslator/translator-ingests/issues/298#issuecomment-3947326576))...

These two MESH IDs are mapped to OrganismTaxon cliques. However, Pubtator classified them as Chemicals, and they seem like Chemicals/Drugs. 

* [MESH:C000598555](https://id.nlm.nih.gov/mesh/C000598555.html) (2,5-dihexyl-N,N'-dicyano-p-quinonediimine): very little info. But Pubtator classifies as Chemical and the name looks like a chemical, so this seems like a **Babel error**
* [MESH:C100843](https://id.nlm.nih.gov/mesh/C100843.html) (Lacteol): supplement with heat-killed Lactobacillus ([brand link](https://lacteolproducts.com/)). Pubtator classifies as Chemical, so maybe it  **"should be" a `biolink:Drug` instead?**
```

Statements to judge:

```text
ResolvesWithType|biolink:ChemicalEntity|MESH:C000598555|conflations=DrugChemical+GeneProtein
    MESH:C000598555 = 2,5-dihexyl-N,N'-dicyano-p-quinonediimine
ResolvesWithType|biolink:ChemicalEntity|MESH:C000598555|conflations=none
    MESH:C000598555 = 2,5-dihexyl-N,N'-dicyano-p-quinonediimine
ResolvesWithType|biolink:ChemicalEntity|MESH:C100843|conflations=none
    MESH:C100843 = Lacteol
ResolvesWithType|biolink:Drug|MESH:C100843|conflations=DrugChemical+GeneProtein
    MESH:C100843 = Lacteol
```

## Babel#1165

Filed 2026-10-28: <https://github.com/NCATSTranslator/Babel/issues/1165>

```text
Sirolimus splits in 2026jul22: conflicting UniChem InChIKeys and loss of SmallMolecule typing

Sirolimus `CHEBI:9168` and `PUBCHEM.COMPOUND:5284616` normalize together in
Babel `2025sep1`, but split in `2026jul22`.

Verified October 28, 2026 on the same CI NodeNorm backend, selecting each
release explicitly with both conflations disabled.
[Babel Explorer comparison](https://translatorsri.github.io/babel-explorer/nodenorm/?curie=CHEBI%3A9168&curie=PUBCHEM.COMPOUND%3A5284616&target=ci).

| Babel Release | Input | Preferred ID | Base Type | Equivalent Entries |
| --- | --- | --- | --- | ---: |
| `2025sep1` | either ID | `CHEBI:9168` | `SmallMolecule` | 16 |
| `2026jul22` | `CHEBI:9168` | `CHEBI:9168` | `ChemicalEntity` | 13 |
| `2026jul22` | `PUBCHEM.COMPOUND:5284616` | `PUBCHEM.COMPOUND:5284616` | `SmallMolecule` | 3 |

[ChEBI 9168](https://www.ebi.ac.uk/chebi/backend/api/public/compound/9168/)
and [PubChem 5284616](https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/5284616/property/InChI,InChIKey/JSON)
both report **`QFJCIRLUMZQUOT-HPLJOQBZSA-N`** and identical full standard
InChIs. **UniChem disagrees:** it associates
[ChEBI 9168 with HPLJOQBZSA](https://www.ebi.ac.uk/unichem/rest/inchikey/QFJCIRLUMZQUOT-HPLJOQBZSA-N),
but [PubChem 5284616 with `QFJCIRLUMZQUOT-KADBNGAOSA-N`](https://www.ebi.ac.uk/unichem/rest/inchikey/QFJCIRLUMZQUOT-KADBNGAOSA-N)
(UniChem source IDs: ChEBI = 7; PubChem = 22).

That discordant structure is what
[PubChem currently assigns to CID 21944094](https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/21944094/property/InChI,InChIKey/JSON),
a different double-bond stereoisomer. This points to a wrong or stale UniChem
PubChem assignment as the likely cause of the split.

**Timing:** the conflicting assignment is already present in the published
[`2026jul22` Concord artifact](https://stars.renci.org/var/babel_outputs/2026jul22/duckdb/Concord.parquet),
dated July 22, 2026. Both keys existed in Babel `2025sep1`; ChEBI's key is
unchanged across the checked snapshots. CI acceptance responses still combined
these IDs on October 11 and 18, 2026, but separated them on October 22.
The exact UniChem reassignment date and CI deployment date are unknown.
```

Statements to judge:

```text
DoesNotResolveWith|CHEBI:9168|PUBCHEM.COMPOUND:21944094|conflations=none
    CHEBI:9168 = sirolimus; PUBCHEM.COMPOUND:21944094 = Rapamycin Immunosuppressant Drug
DoesNotResolveWith|PUBCHEM.COMPOUND:21944094|PUBCHEM.COMPOUND:5284616|conflations=DrugChemical+GeneProtein
    PUBCHEM.COMPOUND:21944094 = Rapamycin Immunosuppressant Drug; PUBCHEM.COMPOUND:5284616 = Sirolimus
ResolvesWithType|biolink:SmallMolecule|CHEBI:9168|conflations=none
    CHEBI:9168 = sirolimus
ResolvesWithType|biolink:SmallMolecule|PUBCHEM.COMPOUND:5284616|conflations=none
    PUBCHEM.COMPOUND:5284616 = Sirolimus
ResolvesWith|CHEBI:79699|PUBCHEM.COMPOUND:6918289|conflations=none
    CHEBI:79699 = Temsirolimus; PUBCHEM.COMPOUND:6918289 = Temsirolimus
ResolvesWith|CHEBI:9168|PUBCHEM.COMPOUND:5284616|conflations=none
    CHEBI:9168 = sirolimus; PUBCHEM.COMPOUND:5284616 = Sirolimus
Resolves|CHEBI:79699|conflations=DrugChemical+GeneProtein
    CHEBI:79699 = Temsirolimus
Resolves|CHEBI:9168|conflations=DrugChemical+GeneProtein
    CHEBI:9168 = sirolimus
Resolves|PUBCHEM.COMPOUND:21944094|conflations=DrugChemical+GeneProtein
    PUBCHEM.COMPOUND:21944094 = Rapamycin Immunosuppressant Drug
Resolves|PUBCHEM.COMPOUND:5284616|conflations=DrugChemical+GeneProtein
    PUBCHEM.COMPOUND:5284616 = Sirolimus
Resolves|PUBCHEM.COMPOUND:6918289|conflations=DrugChemical+GeneProtein
    PUBCHEM.COMPOUND:6918289 = Temsirolimus
```

## Babel#1169

Filed 2026-11-03: <https://github.com/NCATSTranslator/Babel/issues/1169>

```text
Lost MedDRA ids

# MedDRA identifiers stopped normalizing in Babel 2026jul22

## Summary

Between Babel `2025sep1` and `2026jul22`, about 23% of the MedDRA identifiers used by our DrugCentral/FAERS
ingest stopped normalizing. NodeNorm now returns `null` for them. The concepts they used to resolve to are
still there, but their cliques no longer include those MedDRA IDs, and the MedDRA IDs don't appear in any
other clique.

The [2026jul22 release notes](https://github.com/NCATSTranslator/Babel/blob/master/releases/2026jul22/README.md)
cover the related change: UMLS T033/T034 were excluded from disease/phenotype
([Babel #818](https://github.com/NCATSTranslator/Babel/pull/818),
[Babel #569](https://github.com/NCATSTranslator/Babel/issues/569)), and the UMLS identifiers
"carried their SNOMEDCT ... and MEDDRA (22,809 -> 6,409) clique partners with them". That reads as though the
MedDRA IDs moved into the leftover UMLS cliques. What we see is that they are dropped entirely, so they can't
be normalized at all.

## Impact on ROBOKOP

We compared two ORION builds of DrugCentral that use the same upstream data (`11_1_2023`) and differ only in
the Babel version:

| | Babel 2025sep1 | Babel 2026jul22 |
|---|---|---|
| Distinct MedDRA IDs used as FAERS `has_adverse_event` objects | 5,637 | 4,327 |
| FAERS `has_adverse_event` edges | 205,458 | 156,185 |

- 1,310 MedDRA IDs no longer normalize.
- They account for 48,295 FAERS edges lost.
- Under `2025sep1` these IDs resolved to cliques anchored on UMLS (899), HP (254), NCIT (105), MONDO (50)
  and EFO (2).

## Examples

All lookups below are against `https://nodenormalization-sri.renci.org` (NodeNorm 2.5.1, Babel `2026jul22`),
with `conflate=true`. The "2025sep1 result" column is the normalized ID our `2025sep1` build produced for the
same MedDRA ID.

| MedDRA ID | 2025sep1 result | 2026jul22 result | What that former clique looks like now |
|---|---|---|---|
| `MEDDRA:10013709` | `UMLS:C0852908` | `null` | `UMLS:C0852908` "Drug ineffective", `biolink:Phenomenon`, only member is itself |
| `MEDDRA:10011906` | `UMLS:C1306577` | `null` | `UMLS:C1306577` "Death (finding)", `biolink:Phenomenon`, only member is itself |
| `MEDDRA:10016173` | `HP:0002527` | `null` | `HP:0002527` "Falls", still a PhenotypicFeature with `UMLS:C0085639` and 2 SNOMEDCT IDs, no MEDDRA |
| `MEDDRA:10023232` | `HP:0001386` | `null` | `HP:0001386` "Joint swelling", HP + UMLS + SNOMEDCT, no MEDDRA |
| `MEDDRA:10042674` | `NCIT:C3399` | `null` | `NCIT:C3399` "Swelling", only member is itself |
| `MEDDRA:10066901` | `NCIT:C200647` | `null` | `NCIT:C200647` "Treatment Failure", only member is itself |
| `MEDDRA:10035528` | `MONDO:0002049` | `null` | `MONDO:0002049` "thrombocytopenia" still has `MEDDRA:10043554`, `10043555`, `10043560` and `10043569`, but not this one |
| `MEDDRA:10005750` | `MONDO:0005044` | `null` | `MONDO:0005044` "hypertensive disorder" still has seven other MEDDRA IDs, but not this one |

For comparison, these MedDRA IDs still normalize as they did before:

| MedDRA ID | 2026jul22 result |
|---|---|
| `MEDDRA:10033371` | `HP:0012531` "Pain" (clique includes MEDDRA) |
| `MEDDRA:10053762` | `UMLS:C1096117` "Off-Label Treatment" (clique includes MEDDRA) |

## Likely cause

From reading the source on `master`, this looks like a side effect of
[Babel #818](https://github.com/NCATSTranslator/Babel/pull/818):

1. MedDRA IDs only reach disease/phenotype cliques through UMLS. `build_disease_umls_relationships()` in
   `src/createcompendia/diseasephenotype.py` calls `umls.build_sets()`, which emits the UMLS → `MDR` (and
   `SNOMEDCT_US`, `MSH`, `NCI`, `HPO`, `OMIM`) pairs from MRCONSO. `build_sets()` only does this for CUIs
   listed in the disease/phenotype UMLS ID file (`if cui not in umls_ids: continue`).
2. That ID file comes from `write_umls_ids()`, which selects CUIs by semantic-type tree number. #818
   removed `A2.2` (T033 Finding) and `A2.2.1` (T034 Laboratory or Test Result) from that map. So T033/T034
   CUIs are no longer in the file, and no MRCONSO pairs are emitted for them.
3. The two cases then play out differently:
   - **The CUI isn't linked to anything else:** it falls through to the leftover UMLS compendium.
     `write_leftover_umls()` writes each leftover concept as a singleton,
     `TypedClique(node_type=biolink_type, identifiers=[umls_id])`, so the MedDRA (and other MRCONSO) partners
     are dropped.
   - **The CUI is still in an HP/MONDO clique through an ontology cross-reference:** the CUI stays in that
     clique, but its MRCONSO partners are still no longer emitted, because the ID-file filter in step 1 is
     what controls them. The #818 description says T033/T034 concepts "xref'd into a disease/phenotype clique
     via a MONDO/HP/EFO concord are unaffected". That's true for the CUI itself, but not for its MedDRA
     partners.

The CUIs in our examples fit this. All of them are T033 "Finding", based on MedGen semantic types, or on the
`biolink:Phenomenon` type that #816/#818 assign to T033:

| CUI | Semantic type | Where it is in 2026jul22 | Related lost MedDRA ID from the examples |
|---|---|---|---|
| `UMLS:C0852908` Drug ineffective | T033 (typed `biolink:Phenomenon`) | leftover singleton | `MEDDRA:10013709` |
| `UMLS:C1306577` Death (finding) | T033 (typed `biolink:Phenomenon`) | leftover singleton | `MEDDRA:10011906` |
| `UMLS:C0038999` Swelling | Finding | leftover singleton, so `NCIT:C3399` is now on its own too | `MEDDRA:10042674` |
| `UMLS:C0085639` Falls | Finding | still in `HP:0002527` | `MEDDRA:10016173` |
| `UMLS:C0152031` Joint swelling | Finding | still in `HP:0001386` | `MEDDRA:10023232` |
| `UMLS:C0392386` Platelet count below reference range | Finding | still in `MONDO:0002049` | `MEDDRA:10035528` |
| `UMLS:C0497247` Increased blood pressure | Finding | still in `MONDO:0005044` | `MEDDRA:10005750` |

We haven't verified the exact CUI ↔ MedDRA rows in MRCONSO, because we don't have a UMLS license
locally. So the pairings in the last column are inferred from the 2025sep1 cliques and the term labels, not
read from MRCONSO.

Possible fixes:

- Build the MRCONSO concords for every UMLS CUI that ends up in a disease/phenotype clique, not only the
  CUIs claimed by semantic type.
- Keep `A2.2`/`A2.2.1` CUIs in the MRCONSO concord input even though they aren't claimed for typing.
- Have `write_leftover_umls()` attach MRCONSO cross-references (at least `MDR` and `SNOMEDCT_US`) to
  leftover cliques, instead of writing UMLS-only singletons.
```

Statements to judge:

```text
ResolvesWith|HP:0001386|MEDDRA:10023232|conflations=DrugChemical+GeneProtein
    HP:0001386 = Joint swelling; MEDDRA:10023232 = (in a clique called Joint swelling)
ResolvesWith|HP:0002527|MEDDRA:10016173|conflations=DrugChemical+GeneProtein
    HP:0002527 = Falls; MEDDRA:10016173 = (in a clique called Falls)
ResolvesWith|HP:0012531|MEDDRA:10033371|conflations=DrugChemical+GeneProtein
    HP:0012531 = Pain; MEDDRA:10033371 = (in a clique called Pain)
ResolvesWith|MEDDRA:10005750|MONDO:0005044|conflations=DrugChemical+GeneProtein
    MEDDRA:10005750 = (in a clique called hypertension); MONDO:0005044 = hypertensive disorder
ResolvesWith|MEDDRA:10005750|UMLS:C0497247|conflations=DrugChemical+GeneProtein
    MEDDRA:10005750 = (in a clique called hypertension); UMLS:C0497247 = Increase in blood pressure
ResolvesWith|MEDDRA:10011906|UMLS:C1306577|conflations=DrugChemical+GeneProtein
    MEDDRA:10011906 = (in a clique called Death (finding)); UMLS:C1306577 = Death (finding)
ResolvesWith|MEDDRA:10013709|UMLS:C0852908|conflations=DrugChemical+GeneProtein
    MEDDRA:10013709 = (in a clique called Drug ineffective); UMLS:C0852908 = Drug ineffective
ResolvesWith|MEDDRA:10016173|UMLS:C0085639|conflations=DrugChemical+GeneProtein
    MEDDRA:10016173 = (in a clique called Falls); UMLS:C0085639 = Falls
ResolvesWith|MEDDRA:10023232|UMLS:C0152031|conflations=DrugChemical+GeneProtein
    MEDDRA:10023232 = (in a clique called Joint swelling); UMLS:C0152031 = Joint swelling
ResolvesWith|MEDDRA:10035528|MONDO:0002049|conflations=DrugChemical+GeneProtein
    MEDDRA:10035528 = (in a clique called thrombocytopenia); MONDO:0002049 = thrombocytopenia
ResolvesWith|MEDDRA:10035528|UMLS:C0392386|conflations=DrugChemical+GeneProtein
    MEDDRA:10035528 = (in a clique called thrombocytopenia); UMLS:C0392386 = Decreased platelet count
ResolvesWith|MEDDRA:10042674|NCIT:C3399|conflations=DrugChemical+GeneProtein
    MEDDRA:10042674 = (in a clique called Swelling); NCIT:C3399 = Swelling
ResolvesWith|MEDDRA:10042674|UMLS:C0038999|conflations=DrugChemical+GeneProtein
    MEDDRA:10042674 = (in a clique called Swelling); UMLS:C0038999 = Swelling
ResolvesWith|MEDDRA:10053762|UMLS:C1096117|conflations=DrugChemical+GeneProtein
    MEDDRA:10053762 = (in a clique called Off-Label Treatment); UMLS:C1096117 = Off-Label Treatment
ResolvesWith|MEDDRA:10066901|NCIT:C200647|conflations=DrugChemical+GeneProtein
    MEDDRA:10066901 = (in a clique called Treatment Failure); NCIT:C200647 = Treatment Failure
ResolvesWith|MEDDRA:10066901|UMLS:C0162643|conflations=DrugChemical+GeneProtein
    MEDDRA:10066901 = (in a clique called Treatment Failure); UMLS:C0162643 = treatment failure
Resolves|MEDDRA:10005750|conflations=DrugChemical+GeneProtein
    MEDDRA:10005750 = (in a clique called hypertension)
Resolves|MEDDRA:10011906|conflations=DrugChemical+GeneProtein
    MEDDRA:10011906 = (in a clique called Death (finding))
Resolves|MEDDRA:10013709|conflations=DrugChemical+GeneProtein
    MEDDRA:10013709 = (in a clique called Drug ineffective)
Resolves|MEDDRA:10016173|conflations=DrugChemical+GeneProtein
    MEDDRA:10016173 = (in a clique called Falls)
Resolves|MEDDRA:10023232|conflations=DrugChemical+GeneProtein
    MEDDRA:10023232 = (in a clique called Joint swelling)
Resolves|MEDDRA:10033371|conflations=DrugChemical+GeneProtein
    MEDDRA:10033371 = (in a clique called Pain)
Resolves|MEDDRA:10035528|conflations=DrugChemical+GeneProtein
    MEDDRA:10035528 = (in a clique called thrombocytopenia)
Resolves|MEDDRA:10042674|conflations=DrugChemical+GeneProtein
    MEDDRA:10042674 = (in a clique called Swelling)
Resolves|MEDDRA:10053762|conflations=DrugChemical+GeneProtein
    MEDDRA:10053762 = (in a clique called Off-Label Treatment)
Resolves|MEDDRA:10066901|conflations=DrugChemical+GeneProtein
    MEDDRA:10066901 = (in a clique called Treatment Failure)
```

## Babel#1215

Filed 2026-11-03: <https://github.com/NCATSTranslator/Babel/issues/1215>

```text
Several duplicate entities found

As part of investigation into an [ARAX issue](https://github.com/RTXteam/RTX/issues/2407), I stumbled across several instances of [duplicate entities.](https://github.com/RTXteam/RTX/issues/2834).

**Fosinprol**
- CHEBI:5163
- PUBCHEM.COMPOUND:45357796

**Erythromycin**
- CHEBI:42355
- CHEBI:48923

**Azithromycin**
- CHEBI:2955
- UMLS:C0812732

**Acarbose**
- UNII:T58MSI464G
- CHEBI:94035
- CHEBI:2376

**Omeprazole**
- CHEBI:77260
- CHEBI:7772
- RXCUI:616538
```

Statements to judge:

```text
DoesNotResolveWith|CHEBI:2955|UMLS:C0812732|conflations=DrugChemical+GeneProtein
    CHEBI:2955 = azithromycin; UMLS:C0812732 = INJECTION, AZITHROMYCIN, 500 MG ADMINISTERED
DoesNotResolveWith|CHEBI:42355|CHEBI:48923|conflations=DrugChemical+GeneProtein
    CHEBI:42355 = erythromycin A; CHEBI:48923 = erythromycin
DoesNotResolveWith|CHEBI:50275|CHEBI:77260|conflations=DrugChemical+GeneProtein
    CHEBI:50275 = esomeprazole; CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole
DoesNotResolveWith|CHEBI:77260|RXCUI:616538|conflations=DrugChemical+GeneProtein
    CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole; RXCUI:616538 = (in a clique called Konvomep)
ResolvesWith|CHEBI:2376|CHEBI:94035|MESH:D020909|RXCUI:16681|UMLS:C0050393|UNII:T58MSI464G|conflations=DrugChemical+GeneProtein
    CHEBI:2376 = acarbose; CHEBI:94035 = (2R,3R,4R,5S,6R)-5-[[(2R,3R,4R,5S,6R)-5-[[(2R,3R,4S,5S,6R)-3,4-dihydroxy-6-methyl-5-[[(1S,4R,5S,6S)-4,5,6-trihydroxy-3-(hydroxymethyl)-1-cyclohex-2-enyl]amino]-2-oxanyl]oxy]-3,4-dihydroxy-6-(hydroxymethyl)-2-oxanyl]oxy]-6-(hydroxymethyl)oxane-2,3,4-triol; MESH:D020909 = Acarbose; RXCUI:16681 = (in a clique called Acarbose); UMLS:C0050393 = acarbose; UNII:T58MSI464G = ACARBOSE
ResolvesWith|CHEBI:2376|CHEBI:94035|UNII:T58MSI464G|conflations=DrugChemical+GeneProtein
    CHEBI:2376 = acarbose; CHEBI:94035 = (2R,3R,4R,5S,6R)-5-[[(2R,3R,4R,5S,6R)-5-[[(2R,3R,4S,5S,6R)-3,4-dihydroxy-6-methyl-5-[[(1S,4R,5S,6S)-4,5,6-trihydroxy-3-(hydroxymethyl)-1-cyclohex-2-enyl]amino]-2-oxanyl]oxy]-3,4-dihydroxy-6-(hydroxymethyl)-2-oxanyl]oxy]-6-(hydroxymethyl)oxane-2,3,4-triol; UNII:T58MSI464G = ACARBOSE
ResolvesWith|CHEBI:2955|UMLS:C0812732|conflations=DrugChemical+GeneProtein
    CHEBI:2955 = azithromycin; UMLS:C0812732 = INJECTION, AZITHROMYCIN, 500 MG ADMINISTERED
ResolvesWith|CHEBI:42355|CHEBI:48923|conflations=DrugChemical+GeneProtein
    CHEBI:42355 = erythromycin A; CHEBI:48923 = erythromycin
ResolvesWith|CHEBI:5163|MESH:D017328|PUBCHEM.COMPOUND:45357796|RXCUI:50166|UMLS:C0118168|conflations=DrugChemical+GeneProtein
    CHEBI:5163 = fosinopril; MESH:D017328 = Fosinopril; PUBCHEM.COMPOUND:45357796 = Unii-R43D2573WO; RXCUI:50166 = (in a clique called Fosinopril); UMLS:C0118168 = fosinopril
ResolvesWith|CHEBI:5163|PUBCHEM.COMPOUND:45357796|conflations=DrugChemical+GeneProtein
    CHEBI:5163 = fosinopril; PUBCHEM.COMPOUND:45357796 = Unii-R43D2573WO
ResolvesWith|CHEBI:77260|CHEBI:7772|RXCUI:616538|conflations=DrugChemical+GeneProtein
    CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole; CHEBI:7772 = omeprazole; RXCUI:616538 = (in a clique called Konvomep)
ResolvesWith|CHEBI:77260|CHEBI:7772|conflations=DrugChemical+GeneProtein
    CHEBI:77260 = 5-methoxy-2-{[(4-methoxy-3,5-dimethylpyridin-2-yl)methyl]sulfinyl}-1H-benzimidazole; CHEBI:7772 = omeprazole
ResolvesWith|CHEBI:85164|CHEBI:91413|GTOPDB:5936|HMDB:HMDB0255615|PUBCHEM.COMPOUND:135423438|conflations=DrugChemical+GeneProtein
    CHEBI:85164 = nintedanib; CHEBI:91413 = 3-[[4-[methyl-[2-(4-methyl-1-piperazinyl)-1-oxoethyl]amino]anilino]-phenylmethylidene]-2-oxo-1H-indole-6-carboxylic acid methyl ester; GTOPDB:5936 = nintedanib; HMDB:HMDB0255615 = Nintedanib; PUBCHEM.COMPOUND:135423438 = Nintedanib
```

## NameResolution#95

Filed 2023-09-29: <https://github.com/NCATSTranslator/NameResolution/issues/95>

```text
"acp-044 dose a" causes timeout

The string "acp-044 dose a" when submitted will cause a timeout to occur.
```

Statements to judge:

```text
SearchByName|acp-044 dose a|UNII:V69IJ95J08
    UNII:V69IJ95J08 = EBARESDAX
```

## NameResolution#125

Filed 2023-12-05: <https://github.com/NCATSTranslator/NameResolution/issues/125>

```text
Alkaloid gives a good answer, alkaloids does not (getting hung up on an -s)

When you search for Alkaloid, you get the clique for CHEBI:22315, which has Alkaloid as a preferred name, and Alkaloids as a synonym.

But if you search for Akaloids, that CHEBI clique is nowhere to be found and the top result is:

    "curie": "UMLS:C3653469",
    "label": "Alkaloids, excl. rauwolfia, antihypertensives",
    "synonyms": [
      "Alkaloids, excl. rauwolfia",
      "Alkaloids, excl. rauwolfia, antihypertensives"
    ],

I think we might need to think about de-pluralizing
```

Statements to judge:

```text
SearchByName|alkaloids|CHEBI:22315
    CHEBI:22315 = alkaloid
SearchByName|alkaloid|CHEBI:22315
    CHEBI:22315 = alkaloid
```

## NameResolution#127

Filed 2023-12-05: <https://github.com/NCATSTranslator/NameResolution/issues/127>

```text
Rat v rats

"Rats" returns a bunch of individual rat subspecies, but never Rattus norwegicus or other full species

"Rat" returns Rattus but only as the 10th result.  The others are all terms that have "Rat *" in their preferred label.

Like "Rat protein"
```

Statements to judge:

```text
SearchByName|rats|NCBITaxon:10114
    NCBITaxon:10114 = Rattus (rats)
SearchByName|rats|NCBITaxon:10116
    NCBITaxon:10116 = Rattus norvegicus (Norway rat)
SearchByName|rat|NCBITaxon:10114
    NCBITaxon:10114 = Rattus (rats)
SearchByName|rat|NCBITaxon:10116
    NCBITaxon:10116 = Rattus norvegicus (Norway rat)
```

## NameResolution#140

Filed 2024-01-18: <https://github.com/NCATSTranslator/NameResolution/issues/140>

````text
Lookup for "diabetes type ..." takes more than a minute

The API takes more than 1 minute when searching for `diabetes type 2`, and the results give "Diabetes type" first, then "Diabetes type 2" second (we face the same problem with `diabetes type 1`, or if we shuffle the order of the words, e.g. `type 2 diabetes`)

Also note that the synonyms of diabetes type 2 (`MONDO:0005148`) are quite overloaded: a lot of repetitions of the same terms just with a change in the case of the first letter of a word. Maybe this could be the cause of the slow response?

Note that searching for `diabetes` or `diabetes type` respond in less than 2s 

```json
[
  {
    "curie": "UMLS:C1320657",
    "label": "Diabetes type",
    "synonyms": [
      "diabete type",
      "type diabetes",
      "diabetes type",
      "Diabetes type",
      "diabetes types",
      "Diabetes type (observable entity)"
    ],
    "types": [
      "biolink:PhenotypicFeature",
      "biolink:DiseaseOrPhenotypicFeature",
      "biolink:BiologicalEntity",
      "biolink:ThingWithTaxon",
      "biolink:NamedThing",
      "biolink:Entity"
    ],
    "score": 101.836205
  },
  {
    "curie": "MONDO:0005148",
    "label": "type 2 diabetes mellitus",
    "synonyms": [
      "MOD",
      "T2D",
      "AODM",
      "aodm",
      "MODY",
      "MVCD5",
      "niddm",
      "NIDDM",
      "NCDMM",
      "diabetes",
      "diabete type 2",
      "Type 2 Diabetes",
      "diabetes type 2",
      "Diabetes;Type 2",
      "NIDDM; diabetes",
      "type 2 diabetes",
      "Diabetes Type 2",
      "diabetes; NIDDM",
      "Type 2 diabetes",
      "Type II Diabetes",
      "diabetes type ii",
      "type II diabetes",
      "diabetes, type 2",
      "Type II diabetes",
      "Diabetes, Type 2",
      "diabetes, type ii",
      "type II; diabetes",
      "diabetes; type II",
      "Diabetes, Type II",
      "insulin resistance",
      "late onset diabetes",
      "Diabetes;adult onset",
      "nonketotic; diabetes",
      "Adult Onset Diabetes",
      "diabetes; nonketotic",
      "adult onset diabetes",
      "adult-onset diabetes",
      "Adult-Onset Diabetes",
      "DIABETES, ADULT ONSET",
      "adult-onset; diabetes",
      "diabetes; adult-onset",
      "MATURITY-ONSET DIABETES",
      "maturity-onset diabetes",
      "Maturity Onset Diabetes",
      "NIDDM diabetes mellitus",
      "Maturity onset diabetes",
      "maturity onset diabetes",
      "Maturity-Onset Diabetes",
      "Type 2 Diabetes Mellitus",
      "type 2 diabetes mellitus",
      "Stable Diabetes Mellitus",
      "diabetes mellitis type 2",
      "maturity-onset; diabetes",
      "Diabetes, Maturity-Onset",
      "diabetes; maturity-onset",
      "Type 2 diabetes mellitus",
      "TYPE 2 DIABETES MELLITUS",
      "Diabetes mellitus type 2",
      "DIABETES, MATURITY ONSET",
      "diabetes mellitus type 2",
      "diabetes mellitus type ii",
      "Diabetes mellitus Type II",
      "diabetes mellitus, type 2",
      "Diabetes mellitus (NIDDM)",
      "DIABETES MELLITUS, TYPE 2",
      "type ii diabetes mellitus",
      "type II diabetes mellitus",
      "Diabetes mellitus type II",
      "Type II Diabetes Mellitus",
      "Diabetes Mellitus, Type 2",
      "Type II diabetes mellitus",
      "Diabetes mellitus, Type 2",
      "Diabetes Mellitus, Stable",
      "diabetes mellitis type II",
      "Diabetes mellitus, type 2",
      "Diabetes Mellitus, Type II",
      "diabetes mellitus, type II",
      "Diabetes mellitus, type II",
      "DIABETES MELLITUS, TYPE II",
      "ketosis resistant diabetes",
      "Diabetes;non insulin depend",
      "DIABETES, KETOSIS RESISTANT",
      "Slow-Onset Diabetes Mellitus",
      "Diabetes Mellitus, Slow-Onset",
      "Noninsulin Dependent Diabetes",
      "ADULT ONSET DIABETES MELLITUS",
      "Noninsulin-dependent diabetes",
      "Diabetes Mellitus, Slow Onset",
      "adult onset diabetes mellitus",
      "noninsulin dependent diabetes",
      "Adult-Onset Diabetes Mellitus",
      "Non-insulin-dependent diabetes",
      "non-insulin dependent diabetes",
      "Diabetes Mellitus, Adult Onset",
      "Diabetes Mellitus, Adult-Onset",
      "Non-insulin dependent diabetes",
      "Non-Insulin Dependent Diabetes",
      "Diabetes non-insulin dependent",
      "non insulin dependent diabetes",
      "T2DM - type 2 diabetes mellitus",
      "DIABETES MELLITUS (ADULT ONSET)",
      "non-insulin-dependent; diabetes",
      "T2DM - diabetes mellitus type 2",
      "T2DM - Type 2 Diabetes mellitus",
      "diabetes; non-insulin-dependent",
      "Diabetes mellitus - adult onset",
      "Maturity onset diabetes mellitus",
      "Maturity-Onset Diabetes Mellitus",
      "DIABETES MELLITUS NOS LATE ONSET",
      "Maturity Onset Diabetes Mellitus",
      "Diabetes mellitus maturity onset",
      "Diabetes Mellitus, Maturity-Onset",
      "insulin resistance susceptibility",
      "Diabetes Mellitus, Maturity Onset",
      "DIABETES MELLITUS NON INSULIN-DEP",
      "obsolete_type II diabetes mellitus",
      "PON1 ENZYME ACTIVITY, VARIATION IN",
      "insulin resistance, severe, digenic",
      "Diabetes mellitus, adult onset type",
      "Ketosis-Resistant Diabetes Mellitus",
      "Diabetes mellitus type 2 (disorder)",
      "Diabetes Mellitus, Ketosis-Resistant",
      "Diabetes Mellitus, Ketosis Resistant",
      "Type 2 diabetes mellitus (diagnosis)",
      "insulin resistance, susceptibility to",
      "INSULIN RESISTANCE, SUSCEPTIBILITY TO",
      "Noninsulin-Dependent Diabetes Mellitus",
      "noninsulin-dependent diabetes mellitus",
      "noninsulin dependent diabetes mellitus",
      "Noninsulin dependent diabetes mellitus",
      "Noninsulin-dependent diabetes mellitus",
      "NONINSULIN-DEPENDENT DIABETES MELLITUS",
      "Noninsulin Dependent Diabetes Mellitus",
      "Non-insulin dependent diabetes mellitus",
      "Diabetes mellitus non-insulin-dependent",
      "Non-Insulin Dependent Diabetes Mellitus",
      "Non-Insulin-Dependent Diabetes Mellitus",
      "Diabetes Mellitus, Noninsulin-Dependent",
      "Non-insulin-dependent diabetes mellitus",
      "Diabetes Mellitus, Noninsulin Dependent",
      "non-insulin dependent diabetes mellitus",
      "Diabetes mellitus, noninsulin-dependent",
      "non-insulin-dependent diabetes mellitus",
      "DIABETES MELLITUS NON INSULIN DEPENDENT",
      "diabetes mellitus, noninsulin-dependent",
      "DIABETES MELLITUS, NONINSULIN-DEPENDENT",
      "RETINOPATHY, DIABETIC, SUSCEPTIBILITY TO",
      "Diabetes Mellitus, Non Insulin Dependent",
      "DIABETES MELLITUS, NON-INSULIN DEPENDENT",
      "Diabetes Mellitus, Non-Insulin-Dependent",
      "diabetes mellitus, noninsulin-dependent, 2",
      "CORONARY ARTERY DISEASE, SUSCEPTIBILITY TO",
      "CORONARY ARTERY SPASM 2, SUSCEPTIBILITY TO",
      "type 2 diabetes mellitus, susceptibility to",
      "ORGANOPHOSPHATE POISONING, SUSCEPTIBILITY TO",
      "diabetes mellitus, type 2, susceptibility to",
      "TYPE 2 DIABETES MELLITUS, PROTECTION AGAINST",
      "DIABETES MELLITUS, TYPE 2, PROTECTION AGAINST",
      "insulin resistance susceptibility (diagnosis)",
      "diabetes mellitus, type 2, protection against",
      "diabetes mellitus, type II, susceptibility to",
      "type 2 diabetes mellitus non-insulin dependent",
      "Type 2 Diabetes Mellitus Non-Insulin Dependent",
      "NIDDM - Non-insulin dependent diabetes mellitus",
      "diabetes mellitus, noninsulin-dependent, late onset",
      "diabetes mellitus, noninsulin-dependent, association with",
      "diabetes mellitus, noninsulin-dependent, susceptibility to",
      "diabetes mellitus, non-insulin-dependent, susceptibility to",
      "hypertension, insulin resistance-related, susceptibility to",
      "MICROVASCULAR COMPLICATIONS OF DIABETES, SUSCEPTIBILITY TO, 5",
      "MICROVASCULAR COMPLICATIONS OF DIABETES, SUSCEPTIBILITY TO, 5 (finding)"
    ],
    "types": [
      "biolink:Disease",
      "biolink:DiseaseOrPhenotypicFeature",
      "biolink:BiologicalEntity",
      "biolink:ThingWithTaxon",
      "biolink:NamedThing",
      "biolink:Entity"
    ],
    "score": 23.155197
  },
```
````

Statements to judge:

````text
SearchByName|diabetes type 1|MONDO:0005147
    MONDO:0005147 = type 1 diabetes mellitus
SearchByName|diabetes type 2|MONDO:0005148
    MONDO:0005148 = type 2 diabetes mellitus
SearchByName|diabetes|MONDO:0005148
    MONDO:0005148 = type 2 diabetes mellitus
SearchByName|t2d|MONDO:0005148
    MONDO:0005148 = type 2 diabetes mellitus
SearchByName|type 1 diabetes|MONDO:0005147
    MONDO:0005147 = type 1 diabetes mellitus
SearchByName|type 2 diabetes|MONDO:0005148
    MONDO:0005148 = type 2 diabetes mellitus
````
