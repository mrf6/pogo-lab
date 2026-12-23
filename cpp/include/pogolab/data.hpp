#pragma once

#include <array>
#include <cstdint>

#include "pogolab/types.hpp"

namespace pogolab::battle {

struct MoveBuffData {
    int8_t user_attack = 0;
    int8_t user_defense = 0;
    int8_t opponent_attack = 0;
    int8_t opponent_defense = 0;
    float probability = 0.0f;

    [[nodiscard]] constexpr bool has_effect() const noexcept {
        return probability > 0.0f &&
               (user_attack != 0 || user_defense != 0 || opponent_attack != 0 ||
                opponent_defense != 0);
    }
};

struct FastMoveData {
    ElementType type = ElementType::Normal;
    int power = 0;
    int energy_gain = 0;
    int turns = 1;
};

struct ChargedMoveData {
    ElementType type = ElementType::Normal;
    int power = 0;
    int energy_cost = 35;
    MoveBuffData buff{};
    DamageMethod damage_method = DamageMethod::Standard;
    bool instant = false;
    bool ignores_faint = false;
};

struct FormData {
    float attack = 100.0f;
    float defense = 100.0f;
    std::array<ElementType, 2> types = {ElementType::Normal, ElementType::None};
    FastMoveData fast_move{};
    std::array<ChargedMoveData, kMaxChargedMoves> charged_moves{};
    int num_charged_moves = 0;

    int8_t native_atk_stage = 0;
    int8_t native_def_stage = 0;

    FormChangeTrigger trigger = FormChangeTrigger::None;
    int8_t target_form = -1;
    int8_t high_hp_form = -1;
    int8_t low_hp_form = -1;
    // Bitmask of charged move slots that trigger ActivateCharged/ChargedMove
    // (bit 0 = slot 0, bit 1 = slot 1; 0x03 = any slot; 0x00 = none).
    std::uint8_t trigger_move_mask = 0x03;
    float hp_threshold = 0.0f;
    bool protect = false;
    bool has_counter_move = false;
    ChargedMoveData counter_move{};
    int8_t counter_revert_form = -1;
    bool reset_on_switch = false;
    int8_t original_form = 0;
    float animation_time = 0.0f;

    [[nodiscard]] constexpr bool has_type(ElementType t) const noexcept {
        return t != ElementType::None && (types[0] == t || types[1] == t);
    }

    [[nodiscard]] constexpr bool matches_move(int move_idx) const noexcept {
        return move_idx >= 0 && move_idx < kMaxChargedMoves &&
               ((trigger_move_mask & static_cast<std::uint8_t>(1U << move_idx)) != 0U);
    }
};

struct PokemonData {
    float attack = 100.0f;
    float defense = 100.0f;
    int max_hp = 100;
    std::array<ElementType, 2> types = {ElementType::Normal, ElementType::None};
    bool is_shadow = false;
    FastMoveData fast_move{};
    std::array<ChargedMoveData, kMaxChargedMoves> charged_moves{};
    int num_charged_moves = 0;

    std::array<FormData, kMaxForms> forms{};
    int num_forms = 0;

    [[nodiscard]] constexpr bool has_type(ElementType t) const noexcept {
        return t != ElementType::None && (types[0] == t || types[1] == t);
    }

    [[nodiscard]] constexpr const FormData* active_form(int form_idx) const noexcept {
        if (num_forms <= 0 || form_idx < 0 || form_idx >= num_forms) {
            return nullptr;
        }
        return &forms[static_cast<std::size_t>(form_idx)];
    }

    [[nodiscard]] constexpr float active_attack(int form_idx) const noexcept {
        if (const auto* f = active_form(form_idx)) {
            return f->attack;
        }
        return attack;
    }

    [[nodiscard]] constexpr float active_defense(int form_idx) const noexcept {
        if (const auto* f = active_form(form_idx)) {
            return f->defense;
        }
        return defense;
    }

    [[nodiscard]] constexpr const std::array<ElementType, 2>& active_types(int form_idx) const noexcept {
        if (const auto* f = active_form(form_idx)) {
            return f->types;
        }
        return types;
    }

    [[nodiscard]] constexpr bool active_has_type(int form_idx, ElementType t) const noexcept {
        if (const auto* f = active_form(form_idx)) {
            return f->has_type(t);
        }
        return has_type(t);
    }

    [[nodiscard]] constexpr const FastMoveData& active_fast_move(int form_idx) const noexcept {
        if (const auto* f = active_form(form_idx)) {
            return f->fast_move;
        }
        return fast_move;
    }

    [[nodiscard]] constexpr const ChargedMoveData& active_charged_move(int form_idx, int move_idx) const noexcept {
        if (const auto* f = active_form(form_idx)) {
            return f->charged_moves[static_cast<std::size_t>(move_idx)];
        }
        return charged_moves[static_cast<std::size_t>(move_idx)];
    }

    [[nodiscard]] constexpr int active_num_charged_moves(int form_idx) const noexcept {
        if (const auto* f = active_form(form_idx)) {
            return f->num_charged_moves;
        }
        return num_charged_moves;
    }
};

struct TypeChartData {
    std::array<std::array<float, kNumTypes>, kNumTypes> multipliers{};

    TypeChartData() {
        for (auto& row : multipliers) {
            row.fill(1.0f);
        }
    }

    [[nodiscard]] float effectiveness(ElementType attack_type,
                                      const std::array<ElementType, 2>& defender_types) const noexcept {
        if (attack_type == ElementType::None) {
            return 1.0f;
        }
        const auto atk_idx = static_cast<std::size_t>(attack_type);
        float mult = 1.0f;
        for (ElementType def_type : defender_types) {
            if (def_type != ElementType::None) {
                mult *= multipliers[atk_idx][static_cast<std::size_t>(def_type)];
            }
        }
        return mult;
    }
};

}  // namespace pogolab::battle
