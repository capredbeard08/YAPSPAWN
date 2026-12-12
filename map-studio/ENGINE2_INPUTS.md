# Engine 2 — narrated scene planning

A supplied \`scene_plan\` is converted into the renderer's camera path and scene layers automatically.

Each scene contains:
- \`narration_excerpt\`: an exact phrase from the narration. The planner locates it in order and calculates scene timing from its word position.
- \`focus\`: longitude, latitude and camera span.
- Optional \`country\`, \`title\`, \`labels\`, \`zones\`, \`icons\`, \`arrows\` and \`source\` overlays.

The planner creates camera keyframes and timed layers. Whisper then scales the visual timeline to the measured narration duration. You no longer need to hand-author the complete camera and layer arrays.

The scene facts, coordinates, source references and narration must still be researched and supplied. This version does not invent factual geography from a topic alone or silently guess locations. A research/LLM stage can be connected when a supported, credentialed research provider is available.
