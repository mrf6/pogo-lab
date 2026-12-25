#include "pogolab/mechanics.hpp"

#include <algorithm>
#include <cmath>

namespace pogolab::battle {

float stat_stage_multiplier(int stage) noexcept {
    const int clamped = std::clamp(stage, kMinStatStage, kMaxStatStage);
    if (clamped >= 0) {
        return static_cast<float>(4 + clamped) / 4.0f;
    }
    return 4.0f / static_cast<float>(4 - clamped);
}

int calculate_damage(const PokemonData& attacker_data,
                     const PokemonState& attacker_state,
                     const PokemonData& defender_data,
                     const PokemonState& defender_state,
                     int move_power,
                     ElementType move_type,
                     const TypeChartData& type_chart,
                     float extra_multiplier) noexcept {
    const float atk_shadow = attacker_data.is_shadow ? kShadowAttackMultiplier : 1.0f;
    const float def_shadow = defender_data.is_shadow ? kShadowDefenseMultiplier : 1.0f;

    const float base_atk = attacker_data.active_attack(attacker_state.form_idx);
    const float base_def = defender_data.active_defense(defender_state.form_idx);

    const float eff_atk =
        base_atk * stat_stage_multiplier(attacker_state.atk_stage) * atk_shadow;
    const float eff_def =
        base_def * stat_stage_multiplier(defender_state.def_stage) * def_shadow;

    const float stab =
        attacker_data.active_has_type(attacker_state.form_idx, move_type) ? kStabMultiplier : 1.0f;
    const float type_eff =
        type_chart.effectiveness(move_type, defender_data.active_types(defender_state.form_idx));

    const float raw = 0.5f * static_cast<float>(move_power) * (eff_atk / eff_def) * stab *
                      type_eff * extra_multiplier * kPvpBonusMultiplier;
    return static_cast<int>(std::floor(raw)) + 1;
}

int calculate_charged_damage(const PokemonData& attacker_data,
                             const PokemonState& attacker_state,
                             const PokemonData& defender_data,
                             const PokemonState& defender_state,
                             const ChargedMoveData& move,
                             const TypeChartData& type_chart) noexcept {
    if (move.damage_method == DamageMethod::PercentMaxHp) {
        const float raw =
            (static_cast<float>(move.power) / 100.0f) * static_cast<float>(defender_data.max_hp);
        return static_cast<int>(std::floor(raw)) + 1;
    }
    return calculate_damage(attacker_data, attacker_state, defender_data, defender_state,
                            move.power, move.type, type_chart, move.damage_multiplier);
}

int resolve_cmp(const PokemonData& p0,
                const PokemonState& s0,
                const PokemonData& p1,
                const PokemonState& s1,
                SplitMix64& rng) noexcept {
    auto cmp_attack = [](const PokemonData& pd, const PokemonState& ps) noexcept -> float {
        if (const auto* f = pd.active_form(ps.form_idx)) {
            if (f->trigger == FormChangeTrigger::BeforeChargedMove && f->target_form >= 0) {
                return pd.active_attack(f->target_form);
            }
        }
        return pd.active_attack(ps.form_idx);
    };

    // CMP uses base effective Attack only (excludes stat stages and Shadow bonus).
    const float atk0 = cmp_attack(p0, s0);
    const float atk1 = cmp_attack(p1, s1);
    if (atk0 > atk1) {
        return 0;
    }
    if (atk1 > atk0) {
        return 1;
    }
    return rng.next_bool() ? 1 : 0;
}

bool apply_buff(const MoveBuffData& buff,
                PokemonState& attacker_state,
                PokemonState& defender_state,
                SplitMix64& rng) noexcept {
    if (!buff.has_effect()) {
        return false;
    }
    if (buff.probability < 1.0f && rng.next_float() >= buff.probability) {
        return false;
    }

    auto clamp_stage = [](int value) -> int8_t {
        return static_cast<int8_t>(std::clamp(value, kMinStatStage, kMaxStatStage));
    };

    attacker_state.atk_stage = clamp_stage(attacker_state.atk_stage + buff.user_attack);
    attacker_state.def_stage = clamp_stage(attacker_state.def_stage + buff.user_defense);
    defender_state.atk_stage = clamp_stage(defender_state.atk_stage + buff.opponent_attack);
    defender_state.def_stage = clamp_stage(defender_state.def_stage + buff.opponent_defense);
    return true;
}

}  // namespace pogolab::battle
