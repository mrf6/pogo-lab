#include "pogolab/engine.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

#include "pogolab/mechanics.hpp"

namespace pogolab::battle {

namespace {

constexpr int action_to_switch_slot(Action action) noexcept {
    switch (action) {
        case Action::Switch0:
            return 0;
        case Action::Switch1:
            return 1;
        case Action::Switch2:
            return 2;
        default:
            return -1;
    }
}

constexpr Action switch_slot_to_action(int slot) noexcept {
    switch (slot) {
        case 0:
            return Action::Switch0;
        case 1:
            return Action::Switch1;
        case 2:
            return Action::Switch2;
        default:
            return Action::Wait;
    }
}

constexpr int action_to_charged_idx(Action action) noexcept {
    switch (action) {
        case Action::ChargedMove0:
            return 0;
        case Action::ChargedMove1:
            return 1;
        case Action::ChargedMove2:
            return 2;
        default:
            return -1;
    }
}

constexpr Action charged_idx_to_action(int idx) noexcept {
    switch (idx) {
        case 0:
            return Action::ChargedMove0;
        case 1:
            return Action::ChargedMove1;
        case 2:
            return Action::ChargedMove2;
        default:
            return Action::Wait;
    }
}

}  // namespace

BattleEngine::BattleEngine(TypeChartData type_chart, BattleConfig config)
    : type_chart_(type_chart), config_(config) {}

void BattleEngine::reset(const std::vector<PokemonData>& team0,
                         const std::vector<PokemonData>& team1,
                         std::uint64_t seed) {
    if (team0.empty() || team0.size() > static_cast<std::size_t>(kMaxTeamSize)) {
        throw std::invalid_argument("team0 must contain between 1 and 3 Pokemon");
    }
    if (team1.empty() || team1.size() > static_cast<std::size_t>(kMaxTeamSize)) {
        throw std::invalid_argument("team1 must contain between 1 and 3 Pokemon");
    }

    rng_ = SplitMix64(seed);
    state_ = BattleState{};
    last_step_events_ = StepEvents{};
    last_mid_cmp_state_.reset();
    state_.turn = 0;
    state_.time = 0.0f;
    state_.phase = Phase::Turn;
    state_.winner = Winner::None;

    const std::array<const std::vector<PokemonData>*, 2> inputs = {&team0, &team1};
    for (int p = 0; p < 2; ++p) {
        auto& td = team_data_[static_cast<std::size_t>(p)];
        auto& ts = state_.teams[static_cast<std::size_t>(p)];
        ts = TeamState{};
        ts.team_size = static_cast<int>(inputs[static_cast<std::size_t>(p)]->size());
        ts.active_idx = 0;
        ts.shields = config_.initial_shields;
        ts.switch_timer = 0.0f;
        ts.fast_move_cooldown = 0;
        ts.pending_fast_move = false;
        ts.faint_wait_time = 0.0f;

        for (int i = 0; i < ts.team_size; ++i) {
            const PokemonData& pd = (*inputs[static_cast<std::size_t>(p)])[static_cast<std::size_t>(i)];
            if (pd.max_hp <= 0) {
                throw std::invalid_argument("Pokemon max_hp must be positive");
            }
            if (pd.fast_move.turns <= 0) {
                throw std::invalid_argument("Fast move turns must be positive");
            }
            if (pd.num_charged_moves < 0 || pd.num_charged_moves > kMaxChargedMoves) {
                throw std::invalid_argument("num_charged_moves must be between 0 and 3");
            }
            if (pd.num_forms < 0 || pd.num_forms > kMaxForms) {
                throw std::invalid_argument("num_forms must be between 0 and 3");
            }
            for (int f = 0; f < pd.num_forms; ++f) {
                const auto& fd = pd.forms[static_cast<std::size_t>(f)];
                if (fd.fast_move.turns <= 0) {
                    throw std::invalid_argument("Form fast move turns must be positive");
                }
                if (fd.num_charged_moves < 0 || fd.num_charged_moves > kMaxChargedMoves) {
                    throw std::invalid_argument("Form num_charged_moves must be between 0 and 3");
                }
            }
            td[static_cast<std::size_t>(i)] = pd;

            auto& ps = ts.pokemon[static_cast<std::size_t>(i)];
            ps = PokemonState{};
            ps.hp = pd.max_hp;
            ps.max_hp = pd.max_hp;
            ps.energy = 0;
            ps.form_idx = 0;
            ps.revealed = (i == 0);  // Lead is visible at Turn 0.

            // Apply BattleStart form changes (e.g. Minior Core -> Meteor).
            if (const auto* f0 = pd.active_form(0)) {
                if (f0->trigger == FormChangeTrigger::BattleStart && f0->target_form >= 0) {
                    change_form(p, i, f0->target_form);
                }
            }
        }
    }

    sync_rng_state();
}

const PokemonData& BattleEngine::pokemon_data(int player, int slot) const {
    if (player < 0 || player > 1) {
        throw std::out_of_range("player must be 0 or 1");
    }
    const int size = state_.teams[static_cast<std::size_t>(player)].team_size;
    if (slot < 0 || slot >= size) {
        throw std::out_of_range("slot out of range for team");
    }
    return team_data_[static_cast<std::size_t>(player)][static_cast<std::size_t>(slot)];
}

bool BattleEngine::can_switch_to(int player, int slot, bool forced) const noexcept {
    const auto& ts = state_.teams[static_cast<std::size_t>(player)];
    if (slot < 0 || slot >= ts.team_size || slot == ts.active_idx) {
        return false;
    }
    if (!ts.pokemon[static_cast<std::size_t>(slot)].is_alive()) {
        return false;
    }
    if (!forced && ts.switch_timer > 0.0f) {
        return false;
    }
    return true;
}

bool BattleEngine::can_voluntary_switch(int player) const noexcept {
    const auto& ts = state_.teams[static_cast<std::size_t>(player)];
    if (ts.switch_timer > 0.0f) {
        return false;
    }
    for (int i = 0; i < ts.team_size; ++i) {
        if (i != ts.active_idx && ts.pokemon[static_cast<std::size_t>(i)].is_alive()) {
            return true;
        }
    }
    return false;
}

bool BattleEngine::is_action_legal(int player, Action action) const noexcept {
    if (player < 0 || player > 1) {
        return false;
    }
    const auto& ts = state_.teams[static_cast<std::size_t>(player)];

    switch (state_.phase) {
        case Phase::Finished:
            return action == Action::Wait;

        case Phase::ShieldDecision: {
            const int defender = 1 - state_.cm_attacker;
            if (player == defender) {
                return action == Action::Shield || action == Action::NoShield;
            }
            return action == Action::Wait;
        }

        case Phase::PostChargedSwitch: {
            if (action == Action::Wait) {
                return true;
            }
            const int slot = action_to_switch_slot(action);
            return slot >= 0 && can_switch_to(player, slot, /*forced=*/false);
        }

        case Phase::ForcedSwitch: {
            if (ts.active().is_alive()) {
                return action == Action::Wait;
            }
            if (action == Action::Wait) {
                return ts.faint_wait_time < config_.faint_switch_max_time;
            }
            const int slot = action_to_switch_slot(action);
            return slot >= 0 && can_switch_to(player, slot, /*forced=*/true);
        }

        case Phase::Turn: {
            if (ts.fast_move_cooldown > 0) {
                return action == Action::Wait;
            }
            if (action == Action::Wait || action == Action::FastMove) {
                return true;
            }
            const int cm_idx = action_to_charged_idx(action);
            if (cm_idx >= 0) {
                const auto& pd = active_data(player);
                const int form_idx = ts.active().form_idx;
                return cm_idx < pd.active_num_charged_moves(form_idx) &&
                       ts.active().energy >= pd.active_charged_move(form_idx, cm_idx).energy_cost;
            }
            const int slot = action_to_switch_slot(action);
            if (slot >= 0) {
                return can_switch_to(player, slot, /*forced=*/false);
            }
            return false;
        }
    }
    return false;
}

std::vector<Action> BattleEngine::legal_actions(int player) const {
    if (player < 0 || player > 1) {
        throw std::out_of_range("player must be 0 or 1");
    }

    std::vector<Action> actions;
    actions.reserve(6);
    const auto& ts = state_.teams[static_cast<std::size_t>(player)];

    switch (state_.phase) {
        case Phase::Finished:
            actions.push_back(Action::Wait);
            break;

        case Phase::ShieldDecision:
            if (player == 1 - state_.cm_attacker) {
                actions.push_back(Action::Shield);
                actions.push_back(Action::NoShield);
            } else {
                actions.push_back(Action::Wait);
            }
            break;

        case Phase::PostChargedSwitch:
            actions.push_back(Action::Wait);
            for (int i = 0; i < ts.team_size; ++i) {
                if (can_switch_to(player, i, /*forced=*/false)) {
                    actions.push_back(switch_slot_to_action(i));
                }
            }
            break;

        case Phase::ForcedSwitch:
            if (ts.active().is_alive()) {
                actions.push_back(Action::Wait);
            } else {
                for (int i = 0; i < ts.team_size; ++i) {
                    if (can_switch_to(player, i, /*forced=*/true)) {
                        actions.push_back(switch_slot_to_action(i));
                    }
                }
                if (ts.faint_wait_time < config_.faint_switch_max_time) {
                    actions.push_back(Action::Wait);
                }
            }
            break;

        case Phase::Turn:
            if (ts.fast_move_cooldown > 0) {
                actions.push_back(Action::Wait);
            } else {
                actions.push_back(Action::Wait);
                actions.push_back(Action::FastMove);
                const auto& pd = active_data(player);
                const int form_idx = ts.active().form_idx;
                const int num_cm = pd.active_num_charged_moves(form_idx);
                for (int i = 0; i < num_cm; ++i) {
                    if (ts.active().energy >= pd.active_charged_move(form_idx, i).energy_cost) {
                        actions.push_back(charged_idx_to_action(i));
                    }
                }
                for (int i = 0; i < ts.team_size; ++i) {
                    if (can_switch_to(player, i, /*forced=*/false)) {
                        actions.push_back(switch_slot_to_action(i));
                    }
                }
            }
            break;
    }
    return actions;
}

void BattleEngine::step(Action action0, Action action1) {
    if (state_.phase == Phase::Finished) {
        return;
    }
    if (!is_action_legal(0, action0)) {
        throw std::invalid_argument("Illegal action for player 0");
    }
    if (!is_action_legal(1, action1)) {
        throw std::invalid_argument("Illegal action for player 1");
    }

    last_step_events_ = StepEvents{};
    last_mid_cmp_state_.reset();

    switch (state_.phase) {
        case Phase::Turn:
            step_turn(action0, action1);
            break;
        case Phase::ShieldDecision:
            step_shield_decision(action0, action1);
            break;
        case Phase::PostChargedSwitch:
            step_post_charged_switch(action0, action1);
            break;
        case Phase::ForcedSwitch:
            step_forced_switch(action0, action1);
            break;
        case Phase::Finished:
            break;
    }

    sync_rng_state();
}

void BattleEngine::change_form(int player, int slot, int8_t new_form_idx, bool apply_native_stages) noexcept {
    const auto& pd = team_data_[static_cast<std::size_t>(player)][static_cast<std::size_t>(slot)];
    auto& ps = state_.teams[static_cast<std::size_t>(player)].pokemon[static_cast<std::size_t>(slot)];
    if (pd.num_forms <= 0 || new_form_idx < 0 || new_form_idx >= pd.num_forms || ps.form_idx == new_form_idx) {
        return;
    }
    ps.form_idx = new_form_idx;
    if (apply_native_stages) {
        const auto& new_form = pd.forms[static_cast<std::size_t>(new_form_idx)];
        auto clamp_stage = [](int value) -> int8_t {
            return static_cast<int8_t>(std::clamp(value, kMinStatStage, kMaxStatStage));
        };
        if (new_form.enter_atk_stage != 0) {
            ps.atk_stage = clamp_stage(ps.atk_stage + new_form.enter_atk_stage);
        }
        if (new_form.enter_def_stage != 0) {
            ps.def_stage = clamp_stage(ps.def_stage + new_form.enter_def_stage);
        }
    }
}

void BattleEngine::check_hp_form_change(int player) noexcept {
    auto& ts = state_.teams[static_cast<std::size_t>(player)];
    auto& ps = ts.active();
    if (!ps.is_alive() || ps.max_hp <= 0) {
        return;
    }
    const auto& pd = active_data(player);
    const auto* form = pd.active_form(ps.form_idx);
    if (form == nullptr || form->trigger != FormChangeTrigger::BelowHpThreshold || form->target_form < 0) {
        return;
    }
    const float ratio = static_cast<float>(ps.hp) / static_cast<float>(ps.max_hp);
    if (ratio < form->hp_threshold) {
        const float anim_time = form->animation_time;
        change_form(player, ts.active_idx, form->target_form);
        if (anim_time > 0.0f) {
            advance_time(anim_time);
        }
    }
}

void BattleEngine::perform_switch(int player, int slot, bool voluntary) noexcept {
    auto& ts = state_.teams[static_cast<std::size_t>(player)];
    const auto& outgoing_data = active_data(player);
    auto& outgoing_state = ts.active();
    if (const auto* form = outgoing_data.active_form(outgoing_state.form_idx)) {
        if (form->switch_reset_form >= 0 && outgoing_state.form_idx != form->switch_reset_form) {
            change_form(player, ts.active_idx, form->switch_reset_form, /*apply_native_stages=*/false);
        }
    }
    outgoing_state.reset_stages();
    ts.active_idx = slot;
    ts.active().revealed = true;
    ts.fast_move_cooldown = 0;
    ts.pending_fast_move = false;
    ts.faint_wait_time = 0.0f;
    if (voluntary) {
        ts.switch_timer = config_.switch_cooldown;
    }
    last_step_events_.switched[static_cast<std::size_t>(player)] = true;
}

std::array<bool, 2> BattleEngine::apply_voluntary_switches(Action action0, Action action1) noexcept {
    const std::array<Action, 2> actions = {action0, action1};
    std::array<bool, 2> swapped = {false, false};
    for (int p = 0; p < 2; ++p) {
        const int slot = action_to_switch_slot(actions[static_cast<std::size_t>(p)]);
        if (slot >= 0) {
            perform_switch(p, slot, /*voluntary=*/true);
            swapped[static_cast<std::size_t>(p)] = true;
        }
    }
    return swapped;
}

void BattleEngine::advance_time(float seconds, bool skip_timer_p0, bool skip_timer_p1) noexcept {
    if (seconds <= 0.0f) {
        return;
    }
    state_.time += seconds;
    const std::array<bool, 2> skip = {skip_timer_p0, skip_timer_p1};
    for (int p = 0; p < 2; ++p) {
        if (!skip[static_cast<std::size_t>(p)]) {
            auto& timer = state_.teams[static_cast<std::size_t>(p)].switch_timer;
            timer = std::max(0.0f, timer - seconds);
        }
    }
}

void BattleEngine::resolve_timeout() noexcept {
    const int alive0 = state_.teams[0].alive_count();
    const int alive1 = state_.teams[1].alive_count();
    if (alive0 > alive1) {
        state_.winner = Winner::Player0;
    } else if (alive1 > alive0) {
        state_.winner = Winner::Player1;
    } else {
        const float ratio0 = state_.teams[0].remaining_hp_ratio();
        const float ratio1 = state_.teams[1].remaining_hp_ratio();
        constexpr float kEps = 1e-6f;
        if (ratio0 > ratio1 + kEps) {
            state_.winner = Winner::Player0;
        } else if (ratio1 > ratio0 + kEps) {
            state_.winner = Winner::Player1;
        } else {
            state_.winner = Winner::Tie;
        }
    }
    state_.phase = Phase::Finished;
}

bool BattleEngine::check_battle_end() noexcept {
    const int alive0 = state_.teams[0].alive_count();
    const int alive1 = state_.teams[1].alive_count();
    if (alive0 == 0 && alive1 == 0) {
        state_.winner = Winner::Tie;
        state_.phase = Phase::Finished;
        return true;
    }
    if (alive0 == 0) {
        state_.winner = Winner::Player1;
        state_.phase = Phase::Finished;
        return true;
    }
    if (alive1 == 0) {
        state_.winner = Winner::Player0;
        state_.phase = Phase::Finished;
        return true;
    }
    if (state_.time >= config_.max_time) {
        resolve_timeout();
        return true;
    }
    return false;
}

void BattleEngine::finish_turn() noexcept {
    ++state_.turn;
    if (check_battle_end()) {
        return;
    }

    bool needs_forced_switch = false;
    for (int p = 0; p < 2; ++p) {
        auto& ts = state_.teams[static_cast<std::size_t>(p)];
        if (!ts.active().is_alive()) {
            ts.fast_move_cooldown = 0;
            ts.pending_fast_move = false;
            ts.faint_wait_time = 0.0f;

            // If only 1 healthy Pokemon remains on the bench, switch it in automatically
            // without a 12-second faint-switch clock.
            if (ts.alive_count() == 1) {
                for (int i = 0; i < ts.team_size; ++i) {
                    if (i != ts.active_idx && ts.pokemon[static_cast<std::size_t>(i)].is_alive()) {
                        perform_switch(p, i, /*voluntary=*/false);
                        break;
                    }
                }
            } else {
                needs_forced_switch = true;
            }
        }
    }

    state_.phase = needs_forced_switch ? Phase::ForcedSwitch : Phase::Turn;
}

void BattleEngine::resolve_fast_moves(bool swapped0, bool swapped1) noexcept {
    std::array<int, 2> fm_damage = {0, 0};
    std::array<int, 2> fm_energy = {0, 0};

    for (int p = 0; p < 2; ++p) {
        auto& ts = state_.teams[static_cast<std::size_t>(p)];
        if (ts.fast_move_cooldown > 0) {
            --ts.fast_move_cooldown;
            if (ts.fast_move_cooldown == 0 && ts.pending_fast_move) {
                const int def = 1 - p;
                const auto& atk_data = active_data(p);
                const auto& def_data = active_data(def);
                const auto& fm = atk_data.active_fast_move(ts.active().form_idx);
                fm_damage[static_cast<std::size_t>(p)] = calculate_damage(
                    atk_data, ts.active(), def_data, state_.teams[static_cast<std::size_t>(def)].active(),
                    fm.power, fm.type, type_chart_);
                fm_energy[static_cast<std::size_t>(p)] = fm.energy_gain;
                ts.pending_fast_move = false;
                last_step_events_.fast_move_landed[static_cast<std::size_t>(p)] = true;
                last_step_events_.fast_move_slot[static_cast<std::size_t>(p)] =
                    static_cast<int8_t>(ts.active_idx);
            }
        }
    }

    // Apply fast move damage and energy simultaneously.
    for (int p = 0; p < 2; ++p) {
        if (fm_damage[static_cast<std::size_t>(p)] > 0) {
            const int def = 1 - p;
            auto& def_state = state_.teams[static_cast<std::size_t>(def)].active();
            def_state.hp = std::max(0, def_state.hp - fm_damage[static_cast<std::size_t>(p)]);
        }
        if (fm_energy[static_cast<std::size_t>(p)] > 0) {
            auto& atk_state = state_.teams[static_cast<std::size_t>(p)].active();
            atk_state.energy = std::min(config_.max_energy, atk_state.energy + fm_energy[static_cast<std::size_t>(p)]);
        }
    }

    // Check HP-threshold form changes (e.g. Minior Meteor -> Core) after fast move damage.
    check_hp_form_change(0);
    check_hp_form_change(1);

    // Advance battle time by 0.5s (don't tick down a switch timer just set this turn).
    advance_time(config_.turn_time, /*skip_timer_p0=*/swapped0, /*skip_timer_p1=*/swapped1);
    finish_turn();
}

void BattleEngine::step_turn(Action action0, Action action1) {
    const std::array<Action, 2> actions = {action0, action1};

    // 1. Voluntary 1-turn swaps have highest priority.
    // Incoming Pokemon will receive any fast move or charged move landing this turn.
    const std::array<bool, 2> swapped = apply_voluntary_switches(action0, action1);

    // 2. Start fast moves for free players who chose FastMove.
    for (int p = 0; p < 2; ++p) {
        if (!swapped[static_cast<std::size_t>(p)] &&
            actions[static_cast<std::size_t>(p)] == Action::FastMove) {
            auto& ts = state_.teams[static_cast<std::size_t>(p)];
            ts.pending_fast_move = true;
            ts.fast_move_cooldown = active_data(p).active_fast_move(ts.active().form_idx).turns;
            ts.active().revealed_fast = true;
            last_step_events_.fast_move_started[static_cast<std::size_t>(p)] = true;
        }
    }

    // 3. Check for Charged Moves.
    const int cm0 = swapped[0] ? -1 : action_to_charged_idx(actions[0]);
    const int cm1 = swapped[1] ? -1 : action_to_charged_idx(actions[1]);

    if (cm0 >= 0 || cm1 >= 0) {
        if (cm0 >= 0 && cm1 >= 0) {
            const int cmp_winner = resolve_cmp(
                active_data(0), state_.teams[0].active(),
                active_data(1), state_.teams[1].active(),
                rng_);
            const int cmp_loser = 1 - cmp_winner;
            state_.cm_attacker = static_cast<int8_t>(cmp_winner);
            state_.cm_move_idx = static_cast<int8_t>(cmp_winner == 0 ? cm0 : cm1);
            state_.cmp_queued_player = static_cast<int8_t>(cmp_loser);
            state_.cmp_queued_move_idx = static_cast<int8_t>(cmp_loser == 0 ? cm0 : cm1);
        } else if (cm0 >= 0) {
            state_.cm_attacker = 0;
            state_.cm_move_idx = static_cast<int8_t>(cm0);
            state_.cmp_queued_player = -1;
            state_.cmp_queued_move_idx = -1;
        } else {
            state_.cm_attacker = 1;
            state_.cm_move_idx = static_cast<int8_t>(cm1);
            state_.cmp_queued_player = -1;
            state_.cmp_queued_move_idx = -1;
        }
        begin_charged_move();
        return;
    }

    // 4. Normal turn without Charged Moves: resolve fast moves and finish the turn.
    resolve_fast_moves(swapped[0], swapped[1]);
}

void BattleEngine::begin_charged_move() {
    const int d = 1 - state_.cm_attacker;
    if (state_.teams[static_cast<std::size_t>(d)].shields > 0) {
        state_.phase = Phase::ShieldDecision;
    } else {
        resolve_charged_move(/*shielded=*/false);
    }
}

void BattleEngine::step_shield_decision(Action action0, Action action1) {
    const int defender = 1 - state_.cm_attacker;
    const Action def_action = (defender == 0) ? action0 : action1;
    resolve_charged_move(/*shielded=*/def_action == Action::Shield);
}

void BattleEngine::resolve_charged_move(bool shielded) {
    const int a = state_.cm_attacker;
    const int d = 1 - a;
    const int move_idx = state_.cm_move_idx;

    const auto& atk_data = active_data(a);
    const auto& def_data = active_data(d);

    auto& atk_team = state_.teams[static_cast<std::size_t>(a)];
    auto& def_team = state_.teams[static_cast<std::size_t>(d)];
    auto& atk_state = atk_team.active();
    auto& def_state = def_team.active();

    // 0. Pre-attack form change (e.g. Aegislash Shield -> Blade before damage calculation).
    if (const auto* atk_form = atk_data.active_form(atk_state.form_idx)) {
        if (atk_form->trigger == FormChangeTrigger::BeforeChargedMove &&
            atk_form->target_form >= 0 &&
            atk_form->matches_move(move_idx)) {
            change_form(a, atk_team.active_idx, atk_form->target_form);
        }
    }

    const auto& move = atk_data.active_charged_move(atk_state.form_idx, move_idx);

    // 1. Subtract energy, reveal the charged move, and record observable step event.
    atk_state.energy = std::max(0, atk_state.energy - move.energy_cost);
    atk_state.revealed_charged[static_cast<std::size_t>(move_idx)] = true;
    if (last_step_events_.num_charged_moves < 2) {
        auto& ev = last_step_events_.charged_moves[static_cast<std::size_t>(
            last_step_events_.num_charged_moves++)];
        ev.attacker = static_cast<int8_t>(a);
        ev.attacker_slot = static_cast<int8_t>(atk_team.active_idx);
        ev.move_idx = static_cast<int8_t>(move_idx);
        ev.shielded = shielded;
    }

    // 2. Apply Charged Move damage (1 if shielded or blocked by Mimikyu Disguise).
    int cm_damage = 1;
    if (shielded) {
        def_team.shields = std::max(0, def_team.shields - 1);
        // Shield-triggered form change (e.g. Aegislash Blade -> Shield).
        if (const auto* def_form = def_data.active_form(def_state.form_idx)) {
            if (def_form->trigger == FormChangeTrigger::OnShield &&
                def_form->target_form >= 0) {
                change_form(d, def_team.active_idx, def_form->target_form);
            }
        }
    } else {
        const auto* def_form = def_data.active_form(def_state.form_idx);
        const bool blocked_by_form =
            def_form != nullptr &&
            def_form->trigger == FormChangeTrigger::OnUnshieldedChargedHit &&
            def_form->blocks_unshielded_cm;
        if (blocked_by_form) {
            cm_damage = 1;
        } else {
            cm_damage = calculate_charged_damage(
                atk_data, atk_state, def_data, def_state, move, type_chart_);
        }
    }
    def_state.hp = std::max(0, def_state.hp - cm_damage);

    // 3. Apply buff/debuff BEFORE opponent's in-progress fast move damage is calculated.
    apply_buff(move.buff, atk_state, def_state, rng_);

    // 3b. Attacker post-attack form change (e.g. Morpeko toggle, Cramorant Surf/Dive).
    if (const auto* atk_form = atk_data.active_form(atk_state.form_idx)) {
        if (atk_form->trigger == FormChangeTrigger::AfterChargedMove &&
            atk_form->matches_move(move_idx)) {
            if (atk_form->high_hp_form >= 0 && atk_form->low_hp_form >= 0 && atk_state.max_hp > 0) {
                const float hp_ratio =
                    static_cast<float>(atk_state.hp) / static_cast<float>(atk_state.max_hp);
                const int8_t next_form =
                    (hp_ratio > atk_form->hp_threshold) ? atk_form->high_hp_form : atk_form->low_hp_form;
                change_form(a, atk_team.active_idx, next_form);
            } else if (atk_form->target_form >= 0) {
                change_form(a, atk_team.active_idx, atk_form->target_form);
            }
        }
    }

    // 3c. Defender post-attack reactions on unshielded charged moves:
    //     - Mimikyu Disguise -> Busted (with -1 Defense on-enter stage)
    //     - Cramorant Gulping/Gorging -> Gulp Missile counter-attack (even if fainted) + revert
    if (!shielded) {
        if (const auto* def_form = def_data.active_form(def_state.form_idx)) {
            if (def_form->trigger == FormChangeTrigger::OnUnshieldedChargedHit) {
                if (def_form->has_counter_move) {
                    const auto& counter = def_form->counter_move;
                    const float counter_anim_time = def_form->animation_time;
                    const int gm_damage = calculate_charged_damage(
                        def_data, def_state, atk_data, atk_state, counter, type_chart_);
                    atk_state.hp = std::max(0, atk_state.hp - gm_damage);
                    apply_buff(counter.buff, def_state, atk_state, rng_);
                    if (def_form->target_form >= 0) {
                        change_form(d, def_team.active_idx, def_form->target_form,
                                    /*apply_native_stages=*/false);
                    }
                    if (counter_anim_time > 0.0f) {
                        advance_time(counter_anim_time);
                    }
                } else if (def_form->target_form >= 0) {
                    change_form(d, def_team.active_idx, def_form->target_form);
                }
            }
        }
    }

    // 4. Resolve opponent's in-progress fast move (lands on attacker with updated form & stages).
    if (def_team.pending_fast_move) {
        const auto& def_fm = def_data.active_fast_move(def_state.form_idx);
        const int fm_damage = calculate_damage(
            def_data, def_state, atk_data, atk_state,
            def_fm.power, def_fm.type, type_chart_);
        atk_state.hp = std::max(0, atk_state.hp - fm_damage);
        def_state.energy = std::min(config_.max_energy, def_state.energy + def_fm.energy_gain);
        def_team.pending_fast_move = false;
        def_team.fast_move_cooldown = 0;
        last_step_events_.fast_move_landed[static_cast<std::size_t>(d)] = true;
        last_step_events_.fast_move_slot[static_cast<std::size_t>(d)] =
            static_cast<int8_t>(def_team.active_idx);
    }

    // 4b. Check HP-threshold form changes (e.g. Minior Meteor -> Core).
    check_hp_form_change(a);
    check_hp_form_change(d);

    // 5. Advance battle time for the Charged Move animation (8.0s).
    advance_time(config_.charged_move_time);

    state_.cm_attacker = -1;
    state_.cm_move_idx = -1;

    // 6. If the battle ended (KO/timeout) or either active fainted, cancel any queued CMP and finish the turn.
    if (state_.teams[0].alive_count() == 0 || state_.teams[1].alive_count() == 0 ||
        state_.time >= config_.max_time || !atk_state.is_alive() || !def_state.is_alive()) {
        state_.cmp_queued_player = -1;
        state_.cmp_queued_move_idx = -1;
        finish_turn();
        return;
    }

    // 7. If a second CMP Charged Move was queued, resolve it within this same turn.
    if (state_.cmp_queued_player >= 0) {
        state_.cm_attacker = state_.cmp_queued_player;
        state_.cm_move_idx = state_.cmp_queued_move_idx;
        state_.cmp_queued_player = -1;
        state_.cmp_queued_move_idx = -1;
        if (state_.teams[static_cast<std::size_t>(1 - state_.cm_attacker)].shields == 0) {
            last_mid_cmp_state_ = state_;
        }
        begin_charged_move();
        return;
    }

    // 8. Offer 0-turn post-CM switch (within this same turn) if either player can voluntarily switch.
    if (can_voluntary_switch(0) || can_voluntary_switch(1)) {
        state_.phase = Phase::PostChargedSwitch;
    } else {
        finish_turn();
    }
}

void BattleEngine::step_post_charged_switch(Action action0, Action action1) {
    // 0-turn switch: no extra time elapsed, incoming Pokemon acts on the next Turn.
    apply_voluntary_switches(action0, action1);
    finish_turn();
}

void BattleEngine::step_forced_switch(Action action0, Action action1) {
    const std::array<Action, 2> actions = {action0, action1};
    bool anyone_waited = false;

    for (int p = 0; p < 2; ++p) {
        auto& ts = state_.teams[static_cast<std::size_t>(p)];
        if (ts.active().is_alive()) {
            continue;
        }
        const int slot = action_to_switch_slot(actions[static_cast<std::size_t>(p)]);
        if (slot >= 0) {
            perform_switch(p, slot, /*voluntary=*/false);
        } else {
            // Waiting out the faint switch clock (0.5s at a time, up to faint_switch_max_time).
            ts.faint_wait_time += config_.turn_time;
            anyone_waited = true;
        }
    }

    if (anyone_waited) {
        advance_time(config_.turn_time);
        if (check_battle_end()) {
            return;
        }
    }

    if (state_.teams[0].active().is_alive() && state_.teams[1].active().is_alive()) {
        state_.teams[0].faint_wait_time = 0.0f;
        state_.teams[1].faint_wait_time = 0.0f;
        state_.phase = Phase::Turn;
    } else {
        state_.phase = Phase::ForcedSwitch;
    }
}

BattleState BattleEngine::blind_state(int player) const noexcept {
    BattleState copy = state_;
    if (player < 0 || player > 1) {
        return copy;
    }
    const int opp = 1 - player;
    auto& opp_team = copy.teams[static_cast<std::size_t>(opp)];
    for (int i = 0; i < opp_team.team_size; ++i) {
        auto& ps = opp_team.pokemon[static_cast<std::size_t>(i)];
        ps.energy = -1;  // Exact opponent energy is hidden in blind PvP.
        if (!ps.revealed) {
            ps.hp = -1;
            ps.max_hp = -1;
            ps.atk_stage = 0;
            ps.def_stage = 0;
            ps.form_idx = 0;
            ps.revealed_fast = false;
            ps.revealed_charged = {false, false, false};
        }
    }
    if (copy.cm_attacker == opp) {
        copy.cm_move_idx = -1;
    }
    if (copy.cmp_queued_player == opp) {
        copy.cmp_queued_move_idx = -1;
    }
    copy.rng_state = 0;
    return copy;
}

}  // namespace pogolab::battle
