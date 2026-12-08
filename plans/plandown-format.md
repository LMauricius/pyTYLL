# [*] Properties shared by every type
    done: boolean
    id: string

# [Topic] A group of related issues and tasks, usually one per file
    $meta:
      color: '#6b7280'
    area:
      type: string
      description: The module or document the topic covers

# [Issue] A known problem, limitation or open design question
    $meta:
      color: '#c2410c'
    kind:
      type: string
      enum: [bug, blocker, limitation, design, performance]
      description: blocker means other work can't proceed until it is resolved
    severity:
      type: string
      enum: [low, medium, high]

Blocked by:
- [Issue] Blocks
- [Task] Blocks

Blocks:
- [Issue] Blocked by
- [Task] Blocked by

Fixed by:
- [Task] Fixes

# [Task] A unit of planned work
    $meta:
      color: '#2f6fbf'
    effort:
      type: number
      description: Estimated hours

Fixes:
- [Issue] Fixed by

Blocked by:
- [Task] Blocks
- [Issue] Blocks

Blocks:
- [Task] Blocked by
- [Issue] Blocked by

# [Note] A decision, convention or piece of context worth keeping
    $meta:
      color: '#7c3aed'

About:
- [Topic] Notes
- [Issue] Notes
- [Task] Notes
