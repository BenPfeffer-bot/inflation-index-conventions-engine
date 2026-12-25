cmake_minimum_required(VERSION 3.24)

project(iice VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(IICE_BUILD_TESTS "Build the GoogleTest suites" OFF)
option(IICE_BUILD_PYTHON "Build the pybind11 extension iice._core" OFF)

include(FetchContent)
set(FETCHCONTENT_QUIET ON)

FetchContent_Declare(
  tomlplusplus
  GIT_REPOSITORY https://github.com/marzer/tomlplusplus.git
  GIT_TAG efd80e03356af65c7d4e61c56ffb326b34f8d0f4 # v3.5.1
)
FetchContent_MakeAvailable(tomlplusplus)

if(MSVC)
  set(IICE_WARNINGS /W4 /permissive- /utf-8)
else()
  set(IICE_WARNINGS -Wall -Wextra -Wpedantic -Wconversion -Wshadow)
endif()

add_library(iice_core STATIC
  cpp/src/core/decimal.cpp
  cpp/src/core/rational.cpp
  cpp/src/core/rounding.cpp
  cpp/src/core/dates.cpp
  cpp/src/core/error.cpp
  cpp/src/trace/trace.cpp
  cpp/src/fixings/fixing_store.cpp
  cpp/src/conventions/convention.cpp
  cpp/src/calendars/business_calendar.cpp
  cpp/src/calendars/publication_calendar.cpp
  cpp/src/io/csv.cpp
  cpp/src/io/toml_loaders.cpp
  cpp/src/io/data_dir.cpp
  cpp/src/engine.cpp
)
add_library(iice::core ALIAS iice_core)
target_include_directories(iice_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/cpp/include)
target_link_libraries(iice_core PRIVATE tomlplusplus::tomlplusplus)
target_compile_options(iice_core PRIVATE ${IICE_WARNINGS})

if(IICE_BUILD_TESTS)
  enable_testing()
  FetchContent_Declare(
    googletest
    GIT_REPOSITORY https://github.com/google/googletest.git
    GIT_TAG 063de7e9578f82b369302001269680b4b1553359 # v1.18.0
  )
  set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
  set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
  FetchContent_MakeAvailable(googletest)
  add_subdirectory(cpp/tests)
endif()

if(IICE_BUILD_PYTHON)
  # scikit-build-core puts the build environment's site-packages on the search
  # path, so the pybind11 from [build-system].requires is found first; a plain
  # CMake build falls back to FetchContent.
  find_package(Python 3.11 COMPONENTS Interpreter Development.Module REQUIRED)
  find_package(pybind11 3.0 CONFIG QUIET)
  if(NOT pybind11_FOUND)
    FetchContent_Declare(
      pybind11
      GIT_REPOSITORY https://github.com/pybind/pybind11.git
      GIT_TAG 97bf890db679505a14dfe547a5e77bb2bd05dc90 # v3.1.0
    )
    FetchContent_MakeAvailable(pybind11)
  endif()
  pybind11_add_module(_core MODULE bindings/module.cpp)
  target_link_libraries(_core PRIVATE iice_core)
  target_compile_options(_core PRIVATE ${IICE_WARNINGS})
  if(DEFINED SKBUILD_PROJECT_NAME)
    install(TARGETS _core LIBRARY DESTINATION iice)
    # Definitions only: fixings and golden files come from `iice fetch all`. The BTP€i definitions
    # (instruments/IT*.toml) are MEF data whose reuse is UNVERIFIED: `iice fetch mef` writes them.
    install(DIRECTORY data/indices data/conventions data/instruments data/calendars data/sources
      DESTINATION iice/data
      PATTERN ".DS_Store" EXCLUDE
      PATTERN ".update-*" EXCLUDE
      REGEX "/instruments/IT[^/]*\\.toml$" EXCLUDE)
    install(FILES data/sources.toml DESTINATION iice/data)
  endif()
endif()
