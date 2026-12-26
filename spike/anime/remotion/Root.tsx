import { Composition } from "remotion";
import { ToonComposition, toonMetadata } from "@anime-studio/remotion";
import scene from "../stick.scene.json";
import stick from "../stick.toon.json";

export const Root = () => (
  <Composition
    id="StickPullup"
    component={ToonComposition}
    {...toonMetadata(scene as any)}
    defaultProps={{
      scene: scene as any,
      assets: { characters: { stick: stick as any }, lipsync: {} },
    }}
  />
);
