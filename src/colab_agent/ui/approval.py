from prompt_toolkit.shortcuts import PromptSession


async def approval(name: str) -> tuple[str, str]:
    prompt: PromptSession[str] = PromptSession()
    try:
        answer = (
            (
                await prompt.prompt_async(
                    f"[y] Allow once  [a] Always allow {name} this session  [n] Deny  [e] Feedback > "
                )
            )
            .strip()
            .lower()
        )
        if answer == "e":
            return "e", await prompt.prompt_async("Reason for denial > ")
        return answer, ""
    except (KeyboardInterrupt, EOFError):
        return "n", "Cancelled"
