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
  GIT_TAG v3.4.0
  GIT_SHALLOW TRUE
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
    GIT_TAG v1.15.2
    GIT_SHALLOW TRUE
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
  find_package(Python 3.10 COMPONENTS Interpreter Development.Module REQUIRED)
  find_package(pybind11 2.13 CONFIG QUIET)
  if(NOT pybind11_FOUND)
    FetchContent_Declare(
      pybind11
      GIT_REPOSITORY https://github.com/pybind/pybind11.git
      GIT_TAG v2.13.6
      GIT_SHALLOW TRUE
    )
    FetchContent_MakeAvailable(pybind11)
  endif()
  pybind11_add_module(_core MODULE bindings/module.cpp)
  target_link_libraries(_core PRIVATE iice_core)
  target_compile_options(_core PRIVATE ${IICE_WARNINGS})
  if(DEFINED SKBUILD_PROJECT_NAME)
    install(TARGETS _core LIBRARY DESTINATION iice)
    set(IICE_DATA_EXCLUDE_FILE ${CMAKE_CURRENT_SOURCE_DIR}/packaging/data-exclude.txt)
    set(IICE_DATA_EXCLUDE_ARGS)
    if(EXISTS ${IICE_DATA_EXCLUDE_FILE})
      set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${IICE_DATA_EXCLUDE_FILE})
      file(STRINGS ${IICE_DATA_EXCLUDE_FILE} _iice_exclude_lines)
      foreach(_line IN LISTS _iice_exclude_lines)
        string(STRIP "${_line}" _line)
        if(_line STREQUAL "" OR _line MATCHES "^#")
          continue()
        endif()
        if(NOT _line MATCHES "^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*/?$" OR _line MATCHES "(^|/)\\.\\.?(/|$)")
          message(FATAL_ERROR "packaging/data-exclude.txt: invalid path '${_line}'")
        endif()
        string(REGEX REPLACE "/$" "" _line "${_line}")
        if(NOT EXISTS ${CMAKE_CURRENT_SOURCE_DIR}/data/${_line})
          message(STATUS "iice: data/${_line} listed in packaging/data-exclude.txt is not in the source tree (expected in an sdist build, which leaves it out)")
        endif()
        string(REPLACE "." "\\." _regex "${_line}")
        list(APPEND IICE_DATA_EXCLUDE_ARGS REGEX "/data/${_regex}(/.*)?$" EXCLUDE)
        message(STATUS "iice: data/${_line} excluded from the wheel")
      endforeach()
    endif()
    install(DIRECTORY data/ DESTINATION iice/data
      PATTERN "raw" EXCLUDE
      PATTERN ".DS_Store" EXCLUDE
      ${IICE_DATA_EXCLUDE_ARGS})
  endif()
endif()
