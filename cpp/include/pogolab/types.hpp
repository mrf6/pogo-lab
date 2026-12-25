#pragma once

#include <cstdint>

namespace pogolab::battle {

inline constexpr int kNumTypes = 18;
inline constexpr int kMaxTeamSize = 3;
inline constexpr int kMaxChargedMoves = 3;
inline constexpr int kMaxForms = 3;
inline constexpr int kMinStatStage = -4;
inline constexpr int kMaxStatStage = 4;

inline constexpr float kPvpBonusMultiplier = 1.3f;
inline constexpr float kStabMultiplier = 1.2f;
inline constexpr float kShadowAttackMultiplier = 1.2f;
inline constexpr float kShadowDefenseMultiplier = 5.0f / 6.0f;

enum class ElementType : std::uint8_t {
    Normal = 0,
    Fire = 1,
    Water = 2,
    Grass = 3,
    Electric = 4,
    Ice = 5,
    Fighting = 6,
    Poison = 7,
    Ground = 8,
    Flying = 9,
    Psychic = 10,
    Bug = 11,
    Rock = 12,
    Ghost = 13,
    Dragon = 14,
    Dark = 15,
    Steel = 16,
    Fairy = 17,
    None = 255,
};

enum class Phase : std::uint8_t {
    Turn = 0,
    ShieldDecision = 1,
    PostChargedSwitch = 2,
    ForcedSwitch = 3,
    Finished = 4,
};

enum class Action : std::uint8_t {
    Wait = 0,
    FastMove = 1,
    ChargedMove0 = 2,
    ChargedMove1 = 3,
    Switch0 = 4,
    Switch1 = 5,
    Switch2 = 6,
    Shield = 7,
    NoShield = 8,
    ChargedMove2 = 9,
};

enum class DamageMethod : std::uint8_t {
    Standard = 0,
    PercentMaxHp = 1,
};

enum class FormChangeTrigger : std::uint8_t {
    None = 0,
    BattleStart = 1,
    BeforeChargedMove = 2,
    AfterChargedMove = 3,
    OnShield = 4,
    OnUnshieldedChargedHit = 5,
    BelowHpThreshold = 6,
};

enum class Winner : std::uint8_t {
    None = 0,
    Player0 = 1,
    Player1 = 2,
    Tie = 3,
};

struct BattleConfig {
    float max_time = 300.0f;             // 5 minutes
    float turn_time = 0.5f;              // 0.5 seconds per normal turn
    float switch_cooldown = 45.0f;       // 45 seconds
    float charged_move_time = 8.0f;      // 8 seconds per charged move
    float faint_switch_max_time = 12.0f; // 12 seconds
    int initial_shields = 2;
    int max_energy = 100;
};

}  // namespace pogolab::battle
