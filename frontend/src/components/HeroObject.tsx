export type HeroState = 'idle' | 'listening' | 'thinking' | 'speaking'

export function HeroObject({
  state,
  locked = false,
}: {
  state: HeroState
  locked?: boolean
}) {
  return <div aria-hidden="true" className="hero-object" data-object-state={state} data-locked={locked} />
}
