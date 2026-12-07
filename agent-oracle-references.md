# Test Oracles in Computer Science & AI Agent Evaluation: References

A curated list of the foundational papers, books, and modern web resources covering the origin of the **test oracle** concept and its application to AI agent evaluation.

---

## 1. Foundational Academic Papers & Theses

* **Alan M. Turing (1938 / 1939) — *Systems of Logic Based on Ordinals***
  * **Context:** Turing's 1938 Princeton PhD dissertation (published in *Proceedings of the London Mathematical Society*, Series 2, Vol. 45, 1939, pp. 161–228) introduced the theoretical concept of an **oracle machine** ($o$-machine)—a black box capable of answering uncomputable decision problems in a single step.
  * **Links:**
    * [Proceedings PDF (ETH Zürich Archive)](https://people.math.ethz.ch/~halorenz/4students/Literatur/TuringOrdinalLogic.pdf)
    * [Overview on Wikipedia](https://en.wikipedia.org/wiki/Systems_of_Logic_Based_on_Ordinals)

* **William E. Howden (1978) — *Theoretical and Empirical Studies of Program Testing***
  * **Context:** Published in *IEEE Transactions on Software Engineering* (Vol. SE-4, No. 4, July 1978, pp. 293–298) and presented at *ICSE '78*. Howden adapted Turing's concept to software validation and coined the term **test oracle** for the external authority used to verify whether program outputs are correct.
  * **Links:**
    * [IEEE Xplore Record](https://ieeexplore.ieee.org/document/1702537/)
    * [ACM Digital Library Record](https://dl.acm.org/doi/10.5555/800099.803223)

* **Elaine J. Weyuker (1982) — *On Testing Non-Testable Programs***
  * **Context:** Published in *The Computer Journal* (Vol. 25, Issue 4, November 1982, pp. 465–470). Weyuker formalized the **oracle problem**, examining programs where no exact oracle exists or where determining correctness requires prohibitive effort—the exact challenge faced when evaluating open-ended AI agents.
  * **Links:**
    * [Oxford Academic (The Computer Journal)](https://academic.oup.com/comjnl/article-abstract/25/4/465/366384)
    * [Full Text PDF (University of Washington Course Archive)](https://homes.cs.washington.edu/~rjust/courses/CSE503/2021_02_12-reading1.pdf)

---

## 2. Books

* **Alan M. Turing, Andrew W. Appel, & Solomon Feferman (2012) — *Alan Turing's Systems of Logic: The Princeton Thesis***
  * **Context:** Published by Princeton University Press. Includes a facsimile of Turing's original 1938 typescript introducing oracle machines alongside commentary by Andrew Appel and Solomon Feferman on its enduring impact on computer science and automated proof checking.
  * **Links:**
    * [ACM Digital Library Listing](https://dl.acm.org/doi/10.5555/2378446)
    * [Princeton Alumni Weekly Book Feature](https://paw.princeton.edu/new-books/alan-turings-systems-logic-princeton-thesis)

---

## 3. Modern AI Agent Evaluation Websites & Guides

* **Cameron R. Wolfe — *Agent Evals***
  * **Context:** A comprehensive technical deep dive into modern AI agent evaluation harnesses, trajectory graders, LLM-as-a-judge rubrics, and benchmark design.
  * **Link:**
    * [Read on Substack](https://cameronrwolfe.substack.com/p/agent-evals)
