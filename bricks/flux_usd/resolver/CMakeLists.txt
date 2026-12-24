# Built against one Houdini, whose folder is in HFS: a compiled USD plug-in only loads in the version it was made for.
cmake_minimum_required(VERSION 3.17)
project(flux_pins_resolver CXX)

list(APPEND CMAKE_PREFIX_PATH "$ENV{HFS}/toolkit/cmake")
find_package(Houdini REQUIRED)

add_library(flux_pins_resolver SHARED pins_resolver.cpp)
target_link_libraries(flux_pins_resolver Houdini HoudiniThirdParty)
if(MSVC)
    target_compile_options(flux_pins_resolver PRIVATE "/Zc:inline-")
endif()
houdini_configure_target(flux_pins_resolver INSTDIR "${CMAKE_INSTALL_PREFIX}")

add_custom_command(
    TARGET flux_pins_resolver POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy "${CMAKE_CURRENT_SOURCE_DIR}/plugInfo.json" "${CMAKE_INSTALL_PREFIX}"
)
