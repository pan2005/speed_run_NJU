from ..providers.kimi import KimiProvider


class SolverAgent:
    def __init__(self, provider=None):
        self.provider = provider or KimiProvider()

    def solve(self, problem: dict) -> tuple[str, dict]:
        if problem.get("missing_inputs"):
            return (
                "题面不足，暂不生成解题草稿。请先按 needs_user_input.md 补充题面。",
                {
                    "skipped": True,
                    "reason": "missing_problem_statement",
                    "input_chars": problem.get("model_input_chars", 0),
                    "input_tokens_estimate": problem.get("model_input_tokens_estimate", 0),
                },
            )
        return self.provider.solve(problem)
