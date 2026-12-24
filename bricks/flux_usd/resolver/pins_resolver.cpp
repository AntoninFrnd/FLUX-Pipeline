// Freezes the versions that a USD stage reads.
//
// The files of FLUX read each other through live/, the version in use, which moves at every publish. This resolver
// gives the version written in a pins file instead. Every other path is left to the resolver of USD, and so is
// everything when FLUX_USD_PINS is not set: without this library the same files open, on live/.
//
// Pins file, JSON, paths relative to its own folder:
//   { "pins": { "../model/live/hero_live.usda": "../model/v003/hero_v003.usda" } }

#include <pxr/pxr.h>
#include <pxr/base/js/json.h>
#include <pxr/base/tf/diagnostic.h>
#include <pxr/base/tf/getenv.h>
#include <pxr/base/tf/pathUtils.h>
#include <pxr/base/tf/stringUtils.h>
#include <pxr/usd/ar/defaultResolver.h>
#include <pxr/usd/ar/defineResolver.h>

#include <fstream>
#include <string>
#include <unordered_map>

PXR_NAMESPACE_OPEN_SCOPE

namespace {

using Pins = std::unordered_map<std::string, std::string>;

std::string _Key(const std::string& path)
{
    const std::string normal = TfNormPath(path);
#ifdef _WIN32
    return TfStringToLower(normal);
#else
    return normal;
#endif
}

Pins _ReadPins(const std::string& file)
{
    Pins pins;
    if (file.empty()) {
        return pins;
    }

    std::ifstream stream(file);
    const JsValue document = JsParseStream(stream);
    const JsObject content = document.IsObject() ? document.GetJsObject() : JsObject();
    const auto table = content.find("pins");
    if (table == content.end() || !table->second.IsObject()) {
        TF_RUNTIME_ERROR("FLUX: the pins file %s cannot be read, the live versions are used", file.c_str());
        return pins;
    }

    const std::string folder = TfGetPathName(TfAbsPath(file));
    for (const auto& [live, version] : table->second.GetJsObject()) {
        if (version.IsString()) {
            pins[_Key(folder + live)] = TfNormPath(folder + version.GetString());
        }
    }
    return pins;
}

} // namespace

class FluxPinsResolver : public ArDefaultResolver
{
public:
    FluxPinsResolver() : _pins(_ReadPins(TfGetenv("FLUX_USD_PINS"))) {}

protected:
    ArResolvedPath _Resolve(const std::string& assetPath) const override
    {
        const auto pin = _pins.empty() ? _pins.end() : _pins.find(_Key(assetPath));
        if (pin == _pins.end()) {
            return ArDefaultResolver::_Resolve(assetPath);
        }

        // Never live/ in its place: a render would show another version without a word.
        const ArResolvedPath resolved = ArDefaultResolver::_Resolve(pin->second);
        if (!resolved) {
            TF_WARN("FLUX: the version %s is missing", pin->second.c_str());
        }
        return resolved;
    }

private:
    const Pins _pins;
};

AR_DEFINE_RESOLVER(FluxPinsResolver, ArDefaultResolver);

PXR_NAMESPACE_CLOSE_SCOPE
