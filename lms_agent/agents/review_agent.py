class ReviewAgent:
    def review(self, problem: dict, draft: str, model_log: dict) -> str:
        lines = [
            "# Review Notes",
            "",
            f"- 模型输入字符数：{model_log.get('input_chars', 0)}",
            f"- 估算 token 数：{model_log.get('input_tokens_estimate', 0)}",
            f"- 图片输入数：{model_log.get('image_count', 0)}",
            "- 安全策略：不发送整本教材，只发送作业附件图片、用户补充图片或少量选定资产。",
        ]
        if problem.get("missing_inputs"):
            lines.append("- 需要用户补充：是")
            lines.extend(f"  - {item}" for item in problem["missing_inputs"])
        else:
            lines.append("- 需要用户补充：否")
        if "未配置 KIMI_API_KEY" in draft:
            lines.append("- 模型调用：跳过，因为未配置 KIMI_API_KEY。")
        elif model_log.get("skipped"):
            lines.append(f"- 模型调用：跳过，原因 {model_log.get('reason')}。")
        else:
            lines.append("- 模型调用：已尝试。")
        return "\n".join(lines) + "\n"
