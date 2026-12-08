using Crestron.DeviceDrivers.EntityModel;
using Crestron.DeviceDrivers.SDK;
using Crestron.DeviceDrivers.SDK.EntityModel;
using RoonZoneVolume;

[assembly: DriverAssemblyEntryPoint(typeof(EntryPoint))]

namespace RoonZoneVolume
{
    public sealed class EntryPoint : DriverAssemblyEntryPoint
    {
        public override DriverController CreateDriverControllerInstance(DriverControllerCreationArgs args)
        {
            DriverImplementationResources resources = DriverImplementationResources.FromCreationArgs(args, typeof(EntryPoint));
            var receiver = new ZoneVolumeEntity(args, resources);
            var root = new ConfigurableDriverEntity(receiver.ControllerId, receiver, receiver.ConfigurationController);
            return new DispatchingDeviceController(root, args, null);
        }
    }
}
