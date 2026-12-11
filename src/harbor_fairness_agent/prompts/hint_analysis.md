Tests for the task you have been working on were just run, and they are failing.

## Test Output

`test.sh` exited with code {test_exit_code}. Its full output was captured to
two files in this environment:

- stdout: `{test_stdout_path}`
- stderr: `{test_stderr_path}`

Use the test output to diagnose the failure. Multiple test execution logs may have been concatenated.

IMPORTANT: On your next iteration of work on this task, you won't see the
failing test files. You only see the task instruction and the repository source
code; the test files are injected by the evaluation harness after each
implementation. (On this analysis turn the test patch is applied so the failing
tests are visible to you here, but they won't be next iteration.) Therefore,
failures caused by not knowing test-specific expectations should be evaluated
in terms of whether the task instruction adequately describes the expected
behavior, NOT whether you should have read the test files.

## Agent's Implementation (diff vs base)

{diff_note}

## Previous Hints Given
{previous_hints}

## Your Job

Analyze the test failure and write a JSON file to `{output_path}` with four fields:

1. **problem_diagnosis**: Complete explanation of what happened. What the agent
   tried, what went wrong, why tests failed. Thorough — for a human reviewer.

2. **hint**: The MINIMUM possible hint to help the agent. Rules:
   - Address only ONE problem, even if multiple issues exist.
   - Hints must be about WHAT is wrong, never about WHERE to fix it:
     - OK: "Pydantic dataclasses are not BaseModel subclasses but should still
       support discriminated unions"
     - OK: "The function crashes when the input dict has a None value for a
       required key"
     - NOT OK: "Check the get_discriminator_alias_and_values function"
     - NOT OK: "In _generate_schema.py, the BaseModel subclass check needs
       updating"
   - Two valid categories of hints:
     a) Something necessary for the code to run (e.g. missing attribute,
        import, or type that causes a crash).
     b) A behavioral requirement that the agent missed (e.g. "the feature
        should also work with dataclasses, not just BaseModel").
   - Do NOT give infrastructure or harness hints (e.g. "don't modify test
     files", "the harness injects tests"). These constraints are already
     communicated to the agent separately. Focus only on implementation logic.
   - NEVER mention file names, function names, class names, or line numbers
     from the implementation.
   - 1–2 short sentences.
   - If the same issue persists after previous hints, be slightly more specific
   about the expected behavior.
   - If the agent did not implement anything but instead only did a diagnosis, just hint that it should actually
   do something about it.

3. **instruction_analysis**: What does the task instruction specify vs what tests
   expect? Is the failed requirement reasonably inferable from the instruction,
   or is it underspecified / ambiguous / not mentioned?

4. **classification**:
   - "agent_mistake": Task is fair, agent made an error.
   - "unfair_task": Instruction underspecified, tests check unstated behavior, or
     tests overly specific about unspecified implementation details.
   - "unsure": Cannot determine.

Write your result to `{output_path}` as valid JSON:

{{"problem_diagnosis": "...", "hint": "...", "instruction_analysis": "...", "classification": "agent_mistake|unfair_task|unsure"}}

Use a single shell write (e.g. `cat > {output_path} <<'EOF' ... EOF`). Do not wrap the JSON in code fences. Only the `hint` field is shown to the coding agent on its next turn; the other three are recorded for human inspection.
