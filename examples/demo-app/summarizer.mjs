// A second service in the same repo, using a different provider.
import Anthropic from "@anthropic-ai/sdk";

const client = new Anthropic();
const msg = await client.messages.create({
  model: "claude-sonnet-4-5",
  max_tokens: 200,
  messages: [{ role: "user", content: "Summarise this contract clause: ..." }],
});
console.log(msg.content[0].text);
