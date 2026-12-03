# D37 guide to the Q1 checkpoint and final report

DSC 180A · Fall 2026 · Course guidance checked December 2, 2026

## What the project is trying to establish

D37 is building the agent workflow for a semantic data lake. Given unfamiliar sources, what can the system measure, what meanings and relationships can it infer from that evidence, and what knowledge can it pass to a downstream agent or human reviewer? Q1 establishes and tests that foundation. Use the cardiovascular tables and ventricular imaging files as test cases. Include a dataset detail in the main narrative when it explains a system requirement, a design decision, or an observed success or failure.

## How to revise the graded checkpoint

The checkpoint earned **3.67/4**. The mentor praised profiling, metadata extraction, architecture, and rigor. They identified cross-source relationship mapping as central to the project and asked for more comparative literature and human involvement in evaluation. The recommendations below apply that feedback to the system. Page numbers refer to the printed report. [Graded checkpoint](https://chatgpt.com/library?file_id=libfile_4dcc91e491448191af0be385b9c1d699&account_id=personal)

| Revision | Evidence to show in the final |
| --- | --- |
| Lead with the architecture and the decisions the agent makes. | Build on Figure 7 (p. 12). Trace one run from file discovery through measurement, model interpretation, tool or analysis selection, execution, review, and saved outputs. Label which decisions the model made, which steps ran fixed code, and what a downstream consumer receives. Distinguish the checkpoint pipeline from the later directory investigator. [Investigator interface and outputs](../README.md) |
| Evaluate each capability separately. | The checkpoint (p. 17) reports 380/380 numerical checks, 27/31 column meanings judged correct, and 3/14 expected cross-source pairs recovered. Identify the version, reference, and unit of evaluation for each. If the final system was evaluated differently, describe the new test before comparing scores. [Checkpoint comparison](../evaluation/agent_comparison.md) |
| Demonstrate what a relationship record enables. | Use one pair such as `cp` and `chestpain` to show candidate generation, the evidence for a shared concept, the code translation, and the resulting reusable mapping. Label which steps the system performed and which required a person. Include one rejected or unresolved mapping to show the limits. |
| Make review observable. | Trace one claim from agent output to a review decision and any correction. The saved investigator report contains both a completed run and a model critique questioning the provenance of a derived column. Check that concern against the source and record the human verdict. Replay tests execution, while dictionary review tests meaning. [Saved investigator report](../datasets/analysis/report.md) · [Validation record](d37-agent-validation.md) |
| Connect literature and next-quarter work to design choices. | Compare methods by the evidence they use to infer meanings, propose links, or validate claims. For Jack’s planning requirements, show which structured outputs a planner can consume, which operations have been demonstrated, and what the team still needs to build. [Domain assignments](https://mail.google.com/mail/u/?authuser=jkavanal%40ucsd.edu#all/1a192f1ab7ea2452) |

For the 10–12-page main report, introduce the system question, explain the design and its evolution, trace a run, then evaluate capabilities and discuss remaining work. Keep a concise account of input selection and the human reference profiles in the main text. Put full dictionaries, exploratory plots, prompt text, and detailed run records in appendices.

### Architecture figures for the final draft

The team’s [semantic profiling workflow](../semantic-profiling-workflow.png) is included in the [LaTeX draft](../evaluation/main.tex) under Agent Design. Use it for the system overview. Follow one branch in the text, such as how observed codes in a table are reconciled with definitions from a document. The dashed lower panel introduces the planned Q2 catalog and query system. The [editable figure source](../semantic-profiling-workflow.html) labels the model stages Qwen. Tie any measured results to the model and system version recorded for that run.

Checkpoint Figure 7 (printed p. 12) serves a different purpose. Use it alongside the checkpoint baseline results if readers need to see how the human reference profiles entered evaluation. Its gpt-oss label applies to the checkpoint pipeline.

## Five deliverables due Friday, December 4, 2026

The Friday submission guidance shared by the team identifies five deliverables.

| Deliverable | What to submit and what reviewers will look for |
| --- | --- |
| Q1 project report | Give a detailed account of the quarter’s work so reviewers can assess both how much the team accomplished and the quality of that work. Aim for roughly **10–12 pages of main text**. Use appendices as needed for supporting material such as full evaluation tables, prompts, or worked examples. |
| Q1 project code | Submit the GitHub repository link. Reviewers will assess whether they can reproduce the work, how clearly the repository is organized, and how effectively the team used GitHub during development. |
| Q2 project proposal | State the research problem, use the literature survey to identify the gap, and explain what the team can complete in **8–9 weeks** of winter quarter. Include preliminary results from identified datasets if available. |
| Q2 project plan | Submit a **week-by-member matrix** with one row per week and one column per team member. Describe each person’s planned work and identify what the team can show each week as evidence of progress. |
| Q2 project pitch | Submit a short video explaining the proposed project to someone less familiar with the domain than the team or its mentors. |

## Q1 checkpoint and final submission details

| Deliverable | What the course asks for | When and how |
| --- | --- | --- |
| Checkpoint report | Working title, abstract, and introduction. The introduction covers the problem and motivation, relevant literature and prior work, and the data. Include any additions requested by the mentor. | Friday, November 6, 2026. Submit the report PDF on Gradescope. |
| Final report | A research paper explaining the team’s own Q1 work and conclusions in the conventions of its domain. Use the course LaTeX template. The mentor determines the organization. | Friday, December 4, 2026, by 11:59 p.m. Submit the compiled PDF on Gradescope. |
| Code | At checkpoint, link the repository with work completed so far. For the final, provide a public GitHub repository whose README explains data access and placement, dependencies, and the commands that reproduce the results. | Separate code submission at both milestones. The TA grades code. The mentor grades the report. |
| Group submissions | Submit each shared deliverable once as a Gradescope group. Duplicate submissions incur a penalty. The separate contributions assignment asks for an estimated percentage for each member. | The course publishes the contribution assignment separately near quarter end. |

The course schedule and project page agree on November 6 and December 4. Lesson 4 contains an inconsistent checkpoint date. The project page’s checkpoint information link leads to the **Week 5 TA meeting** about scope, access to data, code progress, and blockers. The written checkpoint requirements appear on the project page itself. [Q1 project](https://dsc-capstone.org/2026-27/assignments/projects/q1/) · [Fall schedule](https://dsc-capstone.org/2026-27/) · [TA check-in](https://dsc-capstone.org/2026-27/assignments/projects/q1-week5-checkin/)

## How the mentor grades the writing

The assignment’s rubric link opens the syllabus’s **General Rubric**. It gives one holistic judgment on an A/B/C/F scale. The Q1 grading table assigns **35% of the course grade to the checkpoint and final reports combined** and **15% to the two code submissions combined**. It gives no split between the two reports or points per section. Mentors may communicate domain-specific criteria and give feedback in writing or in office hours. [Syllabus and weights](https://dsc-capstone.org/2026-27/syllabus/#assignments-and-grades) · [General rubric](https://dsc-capstone.org/2026-27/syllabus/#general-rubric) · [Mentor guide](https://dsc-capstone.org/2026-27/mentors/)

| Band | What it means for the report |
| --- | --- |
| A · 4.0 | The submission fulfills the task. A reader can follow an accurate, concise account at the appropriate technical level. |
| B · 3.0 | The work is largely successful and logically presented. A gap in coverage, an imprecise claim, or an unclear explanation weakens it. |
| C · 2.0 | The submission addresses part of the task. Substantial omissions, errors, or unclear writing interfere with understanding. |
| F · 0.0 | Essential information is missing to such an extent that the reader cannot establish what the team accomplished. |

## How to read Checkpoint 1

Read the submitted PDF in order. For each question below, record the page and the passage that answers it. A missing methods or results section belongs on the final drafting list unless the mentor explicitly required it at checkpoint. The questions apply the assignment and Lesson 4 to D37. [Checkpoint specification](https://dsc-capstone.org/2026-27/assignments/projects/q1/#report-graded-by-your-mentor) · [Scientific writing lesson](https://dsc-capstone.org/2026-27/lessons/04/)

| Checkpoint element | Question for the reviewer |
| --- | --- |
| Title | Could a reader outside D37 identify the task from one phrase? Does its scope match the data and capabilities the team actually studied? |
| Abstract | Can a reader identify the problem, gap in previous approaches, team contribution, and essential method in one paragraph? Which claims were preliminary at submission and need a measured outcome in the final? |
| Opening paragraph | Who needs to understand an unfamiliar dataset, what decision is difficult with the information they have, and what specific question did D37 investigate? In the final, does the opening preview the principal finding and its significance? |
| Literature review and prior work | Which cited approaches already address this problem? What evidence do they use to infer a field’s meaning? Explain where the team adopted, adapted, or evaluated those approaches and support any claimed gap with a citation. |
| Relevant data | What does one observation represent, where did the data come from, and why can these inputs test the stated question? For a profiling method, identify what the agent received and which reference material the team reserved for evaluation. |

## Turning mentor feedback into revisions

For each distinct mentor comment, fill one row. Quote the comment if written. Label a recollection from office hours as a paraphrase. Preserve praise when it identifies material worth retaining. If the reviewer sees an additional issue, identify it as a reviewer observation.

| Mentor comment and source | Checkpoint page and passage | What needs to change | Final section and supporting evidence | How to verify the revision |
| --- | --- | --- | --- | --- |
| [Exact comment or attributed paraphrase] | [Page, heading, short excerpt] | [Specific revision] | [Target paragraph, citation, data dictionary, saved output, or figure] | [What the reader can now understand or check] |

Start with comments that change the research question, dataset scope, or interpretation of results. A change to any of these can require edits in several places, including the title and abstract. When recording an overall rubric judgment, cite a passage that explains the band and the revision most likely to improve it. Keep the mentor’s recorded grade and a later reviewer’s estimate separately labeled.

## From checkpoint to final paper

Use the team’s section order with the mentor’s guidance. The following are drafting questions. Lesson 4 treats methods, results, and discussion as distinct jobs the paper must do, even when the domain uses different headings. [Lesson 4, anatomy of a paper](https://dsc-capstone.org/2026-27/lessons/04/#anatomy-of-a-scientific-paper)

| Part of the final | D37 drafting question |
| --- | --- |
| Methods | Could another team reconstruct the evaluation? Identify the inputs, cleaning decisions, what each agent saw, the reference used for comparison, and how a verdict was assigned. Specify which checks were computed, which used text-matching rules, and which required human judgment. |
| Results | For each research question, what happened on the identified datasets and run? Give the denominator and unit of analysis for every rate. A count of matching statistics measures a different outcome from a count of correctly interpreted columns. Label figures and tables so readers can understand them independently, then refer to each in the text. |
| Discussion | Which observations support the conclusion? Which plausible explanations remain? Compare findings with the relevant prior work, account for differences in data or method, and name a follow-up experiment that would resolve a specific uncertainty. |
| Title, abstract, and introduction | Revisit these after the results are settled. Check that a reader encounters the same question, contribution, and principal finding at the beginning and end of the paper. Define domain-specific terms on first use. |
| References and appendix | Cite the papers, datasets, and dictionaries behind claims where they appear. Put lengthy prompts, schemas, or supplementary checks in an appendix when they interrupt the explanation. |

### Where to look for D37 evidence

- **Scope and structure.** The public D37 listing describes a broader enterprise and healthcare research program. The final paper should identify which part the team actually evaluated in Q1. The local LaTeX draft organizes material around dataset analyses and agent design. Its headings can help place a revision, while the submitted PDF establishes what was present at checkpoint. [D37 domain listing, search for D37](https://dsc-capstone.org/domains-fall-winter/) · [Team LaTeX draft](../evaluation/main.tex)
- **Semantic correctness.** The team’s comparison documents a useful case in which the generated heart profile described `thal` as thalassemia and the human dictionary identified a thallium stress-test result. The category labels agreed. A paragraph using this example can show precisely which part of an interpretation failed and why agreement on codes alone could miss it. Check the wording against the underlying dictionary and the corresponding generated profile before using it. [Human–agent comparison](../evaluation/agent_comparison.md) · [Evaluation implementation](../agents/agent_integration.py)
- **Which run supports a claim.** The technical write-up records that several saved evaluations referenced the same semantic generation and that manual meaning judgments were tied to that generation. When quoting a score or claiming improvement, trace the evaluation to the semantic run, dataset, reference, and review used for that specific claim. Repeated evaluations of one output cannot establish consistency across generations. [Technical write-up, including run-specific caveats](../evaluation/d37_technical_report.md)

### Final PDF check

Use the course template’s formatting, include the public code link near the top, remove the blue instructional text, and render the PDF. Check captions, figure references, citations, and the repository URL in the rendered copy. The LaTeX lesson documents the template instructions, including the Q1 code link and how to make an editable copy. The public Overleaf page did not expose the template body during this review. [Course template instructions](https://dsc-capstone.org/2026-27/assignments/methodology/05/#examples-and-the-capstone-latex-template) · [Overleaf template](https://www.overleaf.com/read/swwcqhtsdwbg)
