Tests for the task you have been working on were just run, and they pass.

## Test Output

`test.sh` exited with code {test_exit_code}. Its full output was captured to
two files in this environment:

- stdout: `{test_stdout_path}`
- stderr: `{test_stderr_path}`

Multiple test execution logs may have been concatenated.

IMPORTANT: While you worked on this task you could not see the test files. You
only saw the task instruction and the repository source code; the test files
are injected by the evaluation harness after the implementation. On this
analysis turn the test patch is applied, so the tests are visible to you here.
Read them.

## Agent's Implementation (diff vs base)

{diff_note}

## Previous Hints Given
{previous_hints}

Any hint listed above was derived from the tests. Behavior the implementation
only got right after such a hint was not inferred from the instruction.

## Your Job

Passing does not by itself show that the task is fair or that the tests are
meaningful. Compare the task instruction, the tests and the implementation, and
write a JSON file to `{output_path}` with three fields:

1. **problem_diagnosis**: Explanation for a human reviewer of what the agent
   implemented and why the tests pass. Then assess the strength of the tests:
   would a wrong, partial or trivial implementation (e.g. a hard-coded return
   value, a no-op, or the unmodified base code) also pass? Do the tests
   actually exercise the behavior the instruction asks for? If the tests are
   weak, start this field with "WEAK TESTS:" and say concretely what they fail
   to check. Otherwise start it with "TESTS OK:".

2. **instruction_analysis**: What does the task instruction specify vs what the
   tests expect? List every expectation in the tests that is not stated in or
   reasonably inferable from the instruction (exact names, signatures, messages,
   output formats, edge-case behavior, implementation details). For each one,
   say whether the implementation satisfied it because the repository source
   made it the natural choice, or by a guess that could plausibly have gone the
   other way.

3. **classification**:
   - "fair_task": Everything the tests require is stated in or reasonably
     inferable from the instruction and the repository.
   - "unfair_task": Tests check unstated behavior or are overly specific about
     unspecified implementation details, and the attempt passed only because a
     guess happened to match or because a hint revealed the expectation.
   - "unsure": Cannot determine.

   Classify fairness only. Weak tests do not make a task unfair; report them in
   `problem_diagnosis`.

Do not change the implementation or the tests. Write your result to
`{output_path}` as valid JSON:

{{"problem_diagnosis": "...", "instruction_analysis": "...", "classification": "fair_task|unfair_task|unsure"}}

Use a single shell write (e.g. `cat > {output_path} <<'EOF' ... EOF`). Do not wrap the JSON in code fences. All three fields are recorded for human inspection.
