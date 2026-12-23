"""Optional AWS Bedrock AgentCore Runtime entry point."""

from bedrock_agentcore.runtime import BedrockAgentCoreApp

app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload: dict) -> dict:
    from compony_agents.agents.runtime import invoke_domain_agent

    domain = payload.get("domain", "customer_support")
    message = payload.get("message")
    if not isinstance(domain, str) or not isinstance(message, str) or not message.strip():
        raise ValueError("Payload must include a non-empty message and a string domain")

    result = invoke_domain_agent(domain, message)
    messages = result.get("messages", [])
    response = messages[-1].content if messages else ""
    return {"domain": domain, "response": response}


if __name__ == "__main__":
    app.run()
