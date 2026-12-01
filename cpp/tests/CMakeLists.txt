include(GoogleTest)

set(IICE_TEST_DATA_DIR "${PROJECT_SOURCE_DIR}/data")
set(IICE_TEST_FIXTURES_DIR "${CMAKE_CURRENT_SOURCE_DIR}/fixtures")

function(iice_add_test_suite name prefix)
  add_executable(${name} ${ARGN})
  target_link_libraries(${name} PRIVATE iice_core GTest::gtest_main)
  target_include_directories(${name} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
  target_compile_definitions(${name} PRIVATE
    IICE_TEST_DATA_DIR="${IICE_TEST_DATA_DIR}"
    IICE_TEST_FIXTURES_DIR="${IICE_TEST_FIXTURES_DIR}")
  target_compile_options(${name} PRIVATE ${IICE_WARNINGS})
  gtest_discover_tests(${name} TEST_PREFIX "${prefix}." DISCOVERY_MODE PRE_TEST)
endfunction()

iice_add_test_suite(iice_unit_tests unit
  unit/test_decimal.cpp
  unit/test_rational.cpp
  unit/test_rounding.cpp
  unit/test_dates.cpp
  unit/test_trace.cpp
)

iice_add_test_suite(iice_loader_tests loader
  loader/test_csv.cpp
  loader/test_loaders.cpp
  loader/test_fixing_store.cpp
)

iice_add_test_suite(iice_engine_tests engine
  conventions/test_official_examples.cpp
  edge_cases/test_edge_cases.cpp
)

iice_add_test_suite(iice_golden_tests golden
  golden/test_golden.cpp
)

iice_add_test_suite(iice_data_tests data
  golden/test_data_integrity.cpp
)

iice_add_test_suite(iice_calendar_tests calendars
  calendars/test_calendars.cpp
)
