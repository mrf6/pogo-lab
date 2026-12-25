#include <nanobind/nanobind.h>
#include <nanobind/stl/array.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/vector.h>

#include "pogolab/data.hpp"
#include "pogolab/engine.hpp"
#include "pogolab/mechanics.hpp"
#include "pogolab/state.hpp"
#include "pogolab/types.hpp"

namespace nb = nanobind;
using namespace pogolab::battle;

NB_MODULE(_core, m) {
    m.doc() = "C++20 Pokemon GO PvP battle simulation engine";

    nb::enum_<ElementType>(m, "ElementType")
        .value("NORMAL", ElementType::Normal)
        .value("FIRE", ElementType::Fire)
        .value("WATER", ElementType::Water)
        .value("GRASS", ElementType::Grass)
        .value("ELECTRIC", ElementType::Electric)
        .value("ICE", ElementType::Ice)
        .value("FIGHTING", ElementType::Fighting)
        .value("POISON", ElementType::Poison)
        .value("GROUND", ElementType::Ground)
        .value("FLYING", ElementType::Flying)
        .value("PSYCHIC", ElementType::Psychic)
        .value("BUG", ElementType::Bug)
        .value("ROCK", ElementType::Rock)
        .value("GHOST", ElementType::Ghost)
        .value("DRAGON", ElementType::Dragon)
        .value("DARK", ElementType::Dark)
        .value("STEEL", ElementType::Steel)
        .value("FAIRY", ElementType::Fairy)
        .value("NONE", ElementType::None);

    nb::enum_<Phase>(m, "Phase")
        .value("TURN", Phase::Turn)
        .value("SHIELD_DECISION", Phase::ShieldDecision)
        .value("POST_CHARGED_SWITCH", Phase::PostChargedSwitch)
        .value("FORCED_SWITCH", Phase::ForcedSwitch)
        .value("FINISHED", Phase::Finished);

    nb::enum_<Action>(m, "Action")
        .value("WAIT", Action::Wait)
        .value("FAST_MOVE", Action::FastMove)
        .value("CHARGED_MOVE_0", Action::ChargedMove0)
        .value("CHARGED_MOVE_1", Action::ChargedMove1)
        .value("CHARGED_MOVE_2", Action::ChargedMove2)
        .value("SWITCH_0", Action::Switch0)
        .value("SWITCH_1", Action::Switch1)
        .value("SWITCH_2", Action::Switch2)
        .value("SHIELD", Action::Shield)
        .value("NO_SHIELD", Action::NoShield);

    nb::enum_<DamageMethod>(m, "DamageMethod")
        .value("STANDARD", DamageMethod::Standard)
        .value("PERCENT_MAX_HP", DamageMethod::PercentMaxHp);

    nb::enum_<FormChangeTrigger>(m, "FormChangeTrigger")
        .value("NONE", FormChangeTrigger::None)
        .value("BATTLE_START", FormChangeTrigger::BattleStart)
        .value("BEFORE_CHARGED_MOVE", FormChangeTrigger::BeforeChargedMove)
        .value("AFTER_CHARGED_MOVE", FormChangeTrigger::AfterChargedMove)
        .value("ON_SHIELD", FormChangeTrigger::OnShield)
        .value("ON_UNSHIELDED_CHARGED_HIT", FormChangeTrigger::OnUnshieldedChargedHit)
        .value("BELOW_HP_THRESHOLD", FormChangeTrigger::BelowHpThreshold);

    nb::enum_<Winner>(m, "Winner")
        .value("NONE", Winner::None)
        .value("PLAYER_0", Winner::Player0)
        .value("PLAYER_1", Winner::Player1)
        .value("TIE", Winner::Tie);

    nb::class_<BattleConfig>(m, "BattleConfig")
        .def(nb::init<>())
        .def_rw("max_time", &BattleConfig::max_time)
        .def_rw("turn_time", &BattleConfig::turn_time)
        .def_rw("switch_cooldown", &BattleConfig::switch_cooldown)
        .def_rw("charged_move_time", &BattleConfig::charged_move_time)
        .def_rw("faint_switch_max_time", &BattleConfig::faint_switch_max_time)
        .def_rw("initial_shields", &BattleConfig::initial_shields)
        .def_rw("max_energy", &BattleConfig::max_energy);

    nb::class_<MoveBuffData>(m, "MoveBuffData")
        .def(nb::init<>())
        .def_rw("user_attack", &MoveBuffData::user_attack)
        .def_rw("user_defense", &MoveBuffData::user_defense)
        .def_rw("opponent_attack", &MoveBuffData::opponent_attack)
        .def_rw("opponent_defense", &MoveBuffData::opponent_defense)
        .def_rw("probability", &MoveBuffData::probability)
        .def("has_effect", &MoveBuffData::has_effect);

    nb::class_<FastMoveData>(m, "FastMoveData")
        .def(nb::init<>())
        .def_rw("type", &FastMoveData::type)
        .def_rw("power", &FastMoveData::power)
        .def_rw("energy_gain", &FastMoveData::energy_gain)
        .def_rw("turns", &FastMoveData::turns);

    nb::class_<ChargedMoveData>(m, "ChargedMoveData")
        .def(nb::init<>())
        .def_rw("type", &ChargedMoveData::type)
        .def_rw("power", &ChargedMoveData::power)
        .def_rw("energy_cost", &ChargedMoveData::energy_cost)
        .def_rw("buff", &ChargedMoveData::buff)
        .def_rw("damage_method", &ChargedMoveData::damage_method)
        .def_rw("damage_multiplier", &ChargedMoveData::damage_multiplier);

    nb::class_<FormData>(m, "FormData")
        .def(nb::init<>())
        .def_rw("attack", &FormData::attack)
        .def_rw("defense", &FormData::defense)
        .def_rw("types", &FormData::types)
        .def_rw("fast_move", &FormData::fast_move)
        .def_rw("charged_moves", &FormData::charged_moves)
        .def_rw("num_charged_moves", &FormData::num_charged_moves)
        .def_rw("enter_atk_stage", &FormData::enter_atk_stage)
        .def_rw("enter_def_stage", &FormData::enter_def_stage)
        .def_rw("trigger", &FormData::trigger)
        .def_rw("target_form", &FormData::target_form)
        .def_rw("high_hp_form", &FormData::high_hp_form)
        .def_rw("low_hp_form", &FormData::low_hp_form)
        .def_rw("trigger_move_mask", &FormData::trigger_move_mask)
        .def_rw("hp_threshold", &FormData::hp_threshold)
        .def_rw("blocks_unshielded_cm", &FormData::blocks_unshielded_cm)
        .def_rw("has_counter_move", &FormData::has_counter_move)
        .def_rw("counter_move", &FormData::counter_move)
        .def_rw("switch_reset_form", &FormData::switch_reset_form)
        .def_rw("animation_time", &FormData::animation_time);

    nb::class_<PokemonData>(m, "PokemonData")
        .def(nb::init<>())
        .def_rw("attack", &PokemonData::attack)
        .def_rw("defense", &PokemonData::defense)
        .def_rw("max_hp", &PokemonData::max_hp)
        .def_rw("types", &PokemonData::types)
        .def_rw("is_shadow", &PokemonData::is_shadow)
        .def_rw("fast_move", &PokemonData::fast_move)
        .def_rw("charged_moves", &PokemonData::charged_moves)
        .def_rw("num_charged_moves", &PokemonData::num_charged_moves)
        .def_rw("forms", &PokemonData::forms)
        .def_rw("num_forms", &PokemonData::num_forms);

    nb::class_<TypeChartData>(m, "TypeChartData")
        .def(nb::init<>())
        .def_rw("multipliers", &TypeChartData::multipliers)
        .def("set_multiplier",
             [](TypeChartData& self, ElementType atk, ElementType def, float value) {
                 if (atk != ElementType::None && def != ElementType::None) {
                     self.multipliers[static_cast<std::size_t>(atk)]
                                     [static_cast<std::size_t>(def)] = value;
                 }
             })
        .def("effectiveness", &TypeChartData::effectiveness);

    nb::class_<PokemonState>(m, "PokemonState")
        .def(nb::init<>())
        .def_rw("hp", &PokemonState::hp)
        .def_rw("max_hp", &PokemonState::max_hp)
        .def_rw("energy", &PokemonState::energy)
        .def_rw("atk_stage", &PokemonState::atk_stage)
        .def_rw("def_stage", &PokemonState::def_stage)
        .def_rw("form_idx", &PokemonState::form_idx)
        .def_rw("revealed", &PokemonState::revealed)
        .def_rw("revealed_fast", &PokemonState::revealed_fast)
        .def_rw("revealed_charged", &PokemonState::revealed_charged)
        .def_prop_ro("is_alive", &PokemonState::is_alive);

    nb::class_<ResolvedChargedMove>(m, "ResolvedChargedMove")
        .def(nb::init<>())
        .def_ro("attacker", &ResolvedChargedMove::attacker)
        .def_ro("attacker_slot", &ResolvedChargedMove::attacker_slot)
        .def_ro("move_idx", &ResolvedChargedMove::move_idx)
        .def_ro("shielded", &ResolvedChargedMove::shielded);

    nb::class_<StepEvents>(m, "StepEvents")
        .def(nb::init<>())
        .def_ro("fast_move_started", &StepEvents::fast_move_started)
        .def_ro("fast_move_landed", &StepEvents::fast_move_landed)
        .def_ro("fast_move_slot", &StepEvents::fast_move_slot)
        .def_ro("switched", &StepEvents::switched)
        .def_ro("charged_moves", &StepEvents::charged_moves)
        .def_ro("num_charged_moves", &StepEvents::num_charged_moves);

    nb::class_<TeamState>(m, "TeamState")
        .def_ro("pokemon", &TeamState::pokemon)
        .def_ro("team_size", &TeamState::team_size)
        .def_ro("active_idx", &TeamState::active_idx)
        .def_ro("shields", &TeamState::shields)
        .def_ro("switch_timer", &TeamState::switch_timer)
        .def_ro("fast_move_cooldown", &TeamState::fast_move_cooldown)
        .def_ro("pending_fast_move", &TeamState::pending_fast_move)
        .def_ro("faint_wait_time", &TeamState::faint_wait_time)
        .def_prop_ro("active", [](const TeamState& ts) -> const PokemonState& { return ts.active(); })
        .def_prop_ro("alive_count", &TeamState::alive_count)
        .def_prop_ro("remaining_hp_ratio", &TeamState::remaining_hp_ratio);

    nb::class_<BattleState>(m, "BattleState")
        .def_ro("teams", &BattleState::teams)
        .def_ro("turn", &BattleState::turn)
        .def_ro("time", &BattleState::time)
        .def_ro("phase", &BattleState::phase)
        .def_ro("winner", &BattleState::winner)
        .def_ro("cm_attacker", &BattleState::cm_attacker)
        .def_ro("cm_move_idx", &BattleState::cm_move_idx)
        .def_ro("cmp_queued_player", &BattleState::cmp_queued_player)
        .def_ro("cmp_queued_move_idx", &BattleState::cmp_queued_move_idx)
        .def_ro("rng_state", &BattleState::rng_state);

    nb::class_<BattleEngine>(m, "BattleEngine")
        .def(nb::init<TypeChartData, BattleConfig>(),
             nb::arg("type_chart"),
             nb::arg("config") = BattleConfig{})
        .def("reset",
             &BattleEngine::reset,
             nb::arg("team0"),
             nb::arg("team1"),
             nb::arg("seed") = 0)
        .def("step", &BattleEngine::step, nb::arg("action0"), nb::arg("action1"))
        .def("legal_actions", &BattleEngine::legal_actions, nb::arg("player"))
        .def("is_action_legal", &BattleEngine::is_action_legal, nb::arg("player"), nb::arg("action"))
        .def("state", &BattleEngine::state, nb::rv_policy::reference_internal)
        .def("last_step_events",
             &BattleEngine::last_step_events,
             nb::rv_policy::reference_internal)
        .def("last_mid_cmp_state",
             &BattleEngine::last_mid_cmp_state,
             nb::rv_policy::reference_internal)
        .def("blind_state", &BattleEngine::blind_state, nb::arg("player"))
        .def("config", &BattleEngine::config, nb::rv_policy::reference_internal)
        .def("pokemon_data",
             &BattleEngine::pokemon_data,
             nb::arg("player"),
             nb::arg("slot"),
             nb::rv_policy::reference_internal)
        .def_prop_ro("is_done", &BattleEngine::is_done);

    m.def("stat_stage_multiplier", &stat_stage_multiplier, nb::arg("stage"));
    m.def("calculate_damage",
          &calculate_damage,
          nb::arg("attacker_data"),
          nb::arg("attacker_state"),
          nb::arg("defender_data"),
          nb::arg("defender_state"),
          nb::arg("move_power"),
          nb::arg("move_type"),
          nb::arg("type_chart"),
          nb::arg("extra_multiplier") = 1.0f);
}
