# Jail

A Frappe app for prisoner records, custody (entry/exit), camp inventory and prisoner evaluations. It requires the **Ratings** app and reuses its camps, soldiers, instructors, evaluation templates and scoring. Prisoner results are stored in Jail's own records, never in soldier evaluation logs.

## Users

| User | How to set up | Can do |
|---|---|---|
| Jail Manager | Give the user the **Jail Manager** role | Prisoners, rooms, entry/exit, inventory of every camp |
| Jail Instructor | Create an **Instructor** with a camp and a prisoner category; the role is granted automatically | Evaluate prisoners, view prisoners and inventory of their own camp |

Evaluation templates are created by a System Manager. Give a template a prisoner category to make it a prisoner template; one template cannot mix soldiers and prisoners.

## Rules

- A soldier has at most one prisoner profile; a prisoner can have many stays.
- A prisoner has at most one ongoing stay, also enforced by the database.
- Stays cannot overlap, end before they start, or lie in the future.
- A stay is ongoing until it has an exit date. To undo a wrong exit, a Jail Manager clears the exit date.
- Moving to another camp is an exit followed by an entry, so it counts as a previous entry.
- The release day counts as free.
- While a soldier is in custody, Ratings shows them as **In Jail**: not scored and not absent.
- A System Manager can cancel a Prisoner Evaluation Session, which removes its results.

## Configuration

**Jail Settings > Prisoner Category** is the category given to new prisoners. Any Evaluation Category whose *Evaluates* field is `Prisoner` is a prisoner category, and its *Instructor Role* is the role its instructors receive. Categories can be renamed.

## Installation

```bash
bench get-app <ratings repository>
bench get-app <jail repository>
bench --site <site> install-app jail
bench --site <site> migrate
```

## Tests

```bash
bench --site <test-site> run-tests --module jail.tests.test_jail
```
