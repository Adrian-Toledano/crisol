# Quiz questions from the owner

Saved 2026-12-21, to be answered on another occasion. Purpose: the owner
wants to know the project well enough to understand it, change it, and
answer the questions a recruiter or a manager would ask in an interview
about it. Plan: after the router, review the README, build a small project
with the local AI, then run a quiz. The owner writes some questions first;
later the coordinator adds questions on relevant topics he did not ask.

## Questions asked so far

1. What architecture was used, and why?
2. How is `tune` done?
3. How does `tune` decide the number of plans?
4. What are the input parameters and the output parameters of `tune`?
5. What are the functions `tune` optimizes?
6. How does the GPU communicate with Open WebUI? What is the flow from one
   to the other?
7. What are the capabilities of Open WebUI?
8. What are the contracts, why do we need them, and what do they do? (Added
   2026-12-21. Two kinds are in the project and the answer should tell them
   apart: the import contracts that `make imports` checks, 7 of them, which
   keep the layers apart; and the contract tests in `tests/contracts/`, which
   run the same checks against every implementation of a port, real adapter
   and fake alike.)

## Still to add

- Questions the owner did not ask but a recruiter or manager would
  (decisions, trade-offs, limits, what is not verified).
